"""PROFINET IO telegrams, byte for byte: building them, and explaining them.

The network simulates the wire, not the format: a telegram saved from here opens in Wireshark. Building and explaining
share no code, so an error in one shows up in the other.
"""
import struct
import uuid

from .engine.library import PRIM_INT

PN, IP4, ARP, VLAN = 0x8892, 0x0800, 0x0806, 0x8100
RPC_PORT = 0x8894
IDENTIFY = bytes.fromhex("010ecf000000")             # multicast address of the DCP identify request
BROADCAST = b"\xff" * 6
VENDOR, DEVICE = 0xFFFF, 0x0001                      # nobody's number: these stations are simulated
TICKS = 32                                           # the cycle counter counts 31.25 us
MIN_DATA, MAX_DATA = 40, 1440
GOOD, BAD_CONTROLLER, BAD_DEVICE = 0x80, 0x60, 0x40
RUNNING, STOPPED = 0x35, 0x25                        # data status
REQ_ID, RES_ID, SET_ID, ALARM_LOW = 0xFEFE, 0xFEFF, 0xFEFD, 0xFE01
_IFACE = "-6c97-11d1-8271-00a02442df7d"
DEVICE_IFACE, CONTROLLER_IFACE = uuid.UUID("dea00001" + _IFACE).bytes, uuid.UUID("dea00002" + _IFACE).bytes
DAP_IDENT, OUT_IDENT, IN_IDENT = 1, 0x20, 0x10


# ── process data ─────────────────────────────────────────────────────────────
def size_of(ts):
    """Bytes of a type in a telegram; 0 for a BOOL, which is one bit; None if it cannot be sent"""
    if ts == "BOOL":
        return 0
    if ts.startswith("ENUM:"):
        return 2
    if ts in PRIM_INT:
        lo, hi = PRIM_INT[ts]
        return (hi - lo).bit_length() // 8
    return {"REAL": 4, "LREAL": 8, "TIME": 4, "LTIME": 8}.get(ts)


class Area:
    """Signals that travel together. BOOLs next to each other share a byte."""

    def __init__(self, signals):
        self.signals, self.places, at, bit = signals, [], 0, 8      # signals: [(from, to, type)]
        for _, _, ts in signals:
            n = size_of(ts)
            if n == 0:
                if bit > 7:
                    at, bit = at + 1, 0
                self.places.append((at - 1, bit))
                bit += 1
            else:
                self.places.append((at, None))
                at, bit = at + n, 8
        self.size = at

    def pack(self, values):
        out = bytearray(self.size)
        for (_, _, ts), (at, bit), v in zip(self.signals, self.places, values):
            if bit is not None:
                out[at] |= bool(v) << bit
            elif ts in ("REAL", "LREAL"):
                struct.pack_into(">f" if ts == "REAL" else ">d", out, at, v)
            else:
                n = size_of(ts)
                if ts == "TIME":                     # 32 bits of milliseconds
                    v = max(-2**31, min(2**31 - 1, v))
                out[at:at + n] = (v & (1 << 8 * n) - 1).to_bytes(n, "big")
        return bytes(out)

    def unpack(self, data):
        values = []
        for (_, _, ts), (at, bit) in zip(self.signals, self.places):
            if bit is not None:
                values.append(bool(data[at] >> bit & 1))
            elif ts in ("REAL", "LREAL"):
                values.append(struct.unpack_from(">f" if ts == "REAL" else ">d", data, at)[0])
            else:
                signed = ts not in PRIM_INT or PRIM_INT[ts][0] < 0
                values.append(int.from_bytes(data[at:at + size_of(ts)], "big", signed=signed))
        return values

    def zeros(self):
        return [False if ts == "BOOL" else 0.0 if ts in ("REAL", "LREAL") else 0 for _, _, ts in self.signals]


class Cyclic:
    """The layout of the cyclic telegram in one direction."""

    def __init__(self, out, into, is_out, frame_id):
        self.is_out, self.frame_id, self.area = is_out, frame_id, out if is_out else into
        self.parts, at = [], 0                       # (offset, bytes, what, slot)
        self.objects, self.consumer = [], []         # for the connect request: (slot, subslot, offset)
        for slot, area in ((0, None), (1, out), (2, into)):
            if area is not None and not area.size:
                continue
            mine = slot == 0 and not is_out or area is self.area
            if mine:
                self.objects.append((slot, 1, at))
                if area is not None:
                    self.data_at = at
                    self.parts.append((at, area.size, "data", slot))
                    at += area.size
                    self.status_at = at
                self.parts.append((at, 1, "IOPS", slot))
            else:
                self.consumer.append((slot, 1, at))
                self.parts.append((at, 1, "IOCS", slot))
            at += 1
        self.size = max(MIN_DATA, at)
        self.used = at

    def build(self, dst, src, values, running, t_ms):
        good = GOOD if running else BAD_CONTROLLER if self.is_out else BAD_DEVICE
        data = bytearray(self.size)
        for at, n, what, _ in self.parts:
            if what == "data":
                data[at:at + n] = self.area.pack(values if running else self.area.zeros())
            else:
                data[at] = good
        tail = struct.pack(">HBB", int(t_ms * TICKS) & 0xFFFF, RUNNING if running else STOPPED, 0)
        return tagged(dst, src, 6, self.frame_id) + bytes(data) + tail

    def read(self, frame):
        """What the receiver does -> (values, is the sender in RUN)"""
        data = frame[20:20 + self.size]
        if not self.area.size:
            return [], frame[-2] == RUNNING
        if data[self.status_at] != GOOD:
            return self.area.zeros(), False
        return self.area.unpack(data[self.data_at:self.data_at + self.area.size]), frame[-2] == RUNNING


# ── building ─────────────────────────────────────────────────────────────────
def pad(frame):
    return frame + bytes(max(0, 60 - len(frame)))


def tagged(dst, src, priority, frame_id):
    return dst + src + struct.pack(">HHHH", VLAN, priority << 13, PN, frame_id)


def _dcp(dst, src, frame_id, service, kind, xid, delay, blocks):
    body = b"".join(b + bytes(len(b) % 2) for b in blocks)
    return pad(dst + src + struct.pack(">HHBBIHH", PN, frame_id, service, kind, xid, delay, len(body)) + body)


def _option(option, sub, content):
    return struct.pack(">BBH", option, sub, len(content)) + content


def dcp_identify(src, station, xid):
    return _dcp(IDENTIFY, src, REQ_ID, 5, 0, xid, 1, [_option(2, 2, station.encode())])


def dcp_identified(dst, src, station, ip, xid):
    info = bytes(2)
    return _dcp(dst, src, RES_ID, 5, 1, xid, 0, [
        _option(2, 1, info + b"plc-notebook"), _option(2, 2, info + station.encode()),
        _option(2, 3, info + struct.pack(">HH", VENDOR, DEVICE)), _option(2, 4, info + b"\x01\x00"),
        _option(1, 2, struct.pack(">H", bool(any(ip))) + ip + (b"\xff\xff\xff\x00" if any(ip) else bytes(4)) + bytes(4))])


def dcp_set_ip(dst, src, ip, xid):
    return _dcp(dst, src, SET_ID, 4, 0, xid, 0, [_option(1, 2, bytes(2) + ip + b"\xff\xff\xff\x00" + bytes(4))])


def dcp_set_done(dst, src, xid):
    return _dcp(dst, src, SET_ID, 4, 1, xid, 0, [_option(5, 4, b"\x01\x02\x00")])


def arp(dst, src, asks, src_ip, dst_ip):
    return pad((BROADCAST if asks else dst) + src + struct.pack(">HHHBBH", ARP, 1, IP4, 6, 4, 1 if asks else 2)
               + src + src_ip + (bytes(6) if asks else dst) + dst_ip)


def _sum(data):
    data += bytes(len(data) % 2)
    total = sum(struct.unpack(f">{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def udp(dst, src, dst_ip, src_ip, dst_port, src_port, number, payload):
    n = 8 + len(payload)
    head = struct.pack(">HHHH", src_port, dst_port, n, 0)
    check = _sum(src_ip + dst_ip + struct.pack(">HH", 17, n) + head + payload) or 0xFFFF
    ip = struct.pack(">BBHHHBBH", 0x45, 0, 20 + n, number & 0xFFFF, 0, 64, 17, 0) + src_ip + dst_ip
    ip = ip[:10] + struct.pack(">H", _sum(ip)) + ip[12:]
    return pad(dst + src + struct.pack(">H", IP4) + ip + head[:6] + struct.pack(">H", check) + payload)


def rpc(kind, iface, activity, seq, operation, blocks):
    """kind: 0 request, 2 response"""
    body = b"".join(blocks)
    n = len(body)
    args = struct.pack(">IIIII", MAX_ARGS if kind == 0 else 0, n, MAX_ARGS if kind == 0 else n, 0, n) + body
    obj = uuid.UUID(f"dea00000-6c97-11d1-8271-0001{DEVICE:04x}{VENDOR:04x}").bytes
    return struct.pack(">BBBBBBBB", 4, kind, 0x20 if kind == 0 else 0x0A, 0, 0, 0, 0, 0) + obj + iface + activity \
        + struct.pack(">IIIHHHHHBB", 0, 1, seq, operation, 0xFFFF, 0xFFFF, len(args), 0, 0, 0) + args


MAX_ARGS = 16696


def _block(kind, content):
    return struct.pack(">HHBB", kind, len(content) + 2, 1, 0) + content


class Relation:
    """What controller and device agree on when they connect (the "application relation")."""

    def __init__(self, session, ar, activity, out, into, update, watchdog, controller, mac):
        self.session, self.ar, self.activity = session, ar, activity
        self.out, self.into, self.update, self.watchdog = out, into, update, watchdog      # out, into: Cyclic
        self.controller, self.mac = controller, mac

    def connect(self):
        name = self.controller.encode()
        obj = uuid.UUID(f"dea00000-6c97-11d1-8271-0001{DEVICE:04x}{VENDOR:04x}").bytes
        blocks = [_block(0x0101, struct.pack(">H", 1) + self.ar + struct.pack(">H", self.session) + self.mac + obj
                         + struct.pack(">IHHH", 0x11, 600, PN, len(name)) + name)]
        for number, cr in ((1, self.into), (2, self.out)):
            # The device chooses the frame ID of what it receives; the controller that of what it receives.
            frame_id = 0xFFFF if cr.is_out else cr.frame_id
            content = struct.pack(">HHHIHHHHHHIHHH", number, number, PN, 2, cr.size, frame_id, 32, self.update, 1, 0,
                                  0xFFFFFFFF, self.watchdog, self.watchdog, 0xC000) + bytes(6)
            content += struct.pack(">HIH", 1, 0, len(cr.objects)) + b"".join(struct.pack(">HHH", *o) for o in cr.objects)
            content += struct.pack(">H", len(cr.consumer)) + b"".join(struct.pack(">HHH", *o) for o in cr.consumer)
            blocks.append(_block(0x0102, content))
        blocks.append(_block(0x0103, struct.pack(">HHIHHHHHH", 1, PN, 0, 1, 3, 1, 200, 0xC000, 0xA000)))
        for slot, ident, properties, kind, size in ((0, DAP_IDENT, 0, 1, 0), (1, OUT_IDENT, 2, 2, self.out.area.size),
                                                    (2, IN_IDENT, 1, 1, self.into.area.size)):
            if slot == 0 or size:
                blocks.append(_block(0x0104, struct.pack(">HIHIHHHIHHHBB", 1, 0, slot, ident, 0, 1, 1, ident, properties,
                                                         kind, size, 1, 1)))
        return rpc(0, DEVICE_IFACE, self.activity, 0, 0, blocks)

    def connected(self, mac):
        return rpc(2, DEVICE_IFACE, self.activity, 0, 0, [
            _block(0x8101, struct.pack(">H", 1) + self.ar + struct.pack(">H", self.session) + mac + struct.pack(">H", PN)),
            _block(0x8102, struct.pack(">HHH", 1, 1, self.into.frame_id)), _block(0x8102, struct.pack(">HHH", 2, 2, self.out.frame_id)),
            _block(0x8103, struct.pack(">HHH", 1, 1, 200))])

    def control(self, kind, command, answer=False):
        """kind 0x0110: the controller has sent all parameters. 0x0112: the device is ready."""
        to_controller = kind == 0x0112
        body = struct.pack(">H", 0) + self.ar + struct.pack(">HHHH", self.session, 0, command, 0)
        return rpc(2 if answer else 0, CONTROLLER_IFACE if to_controller else DEVICE_IFACE, self.activity, 1, 4,
                   [_block(kind | 0x8000 if answer else kind, body)])


def abort(dst, src):
    """The watchdog has expired: this ends the connection."""
    return pad(tagged(dst, src, 5, ALARM_LOW) + struct.pack(">HHBBHHH", 1, 1, 0x14, 1, 0xFFFF, 0xFFFE, 4)
               + bytes.fromhex("cf81fd05"))


# ── explaining ───────────────────────────────────────────────────────────────
class _Reader:
    """Walks through the bytes. Every field becomes {n: name, v: value, e: explanation, at: [first, end], sub: [...]}."""

    def __init__(self, data):
        self.data, self.p, self.top = data, 0, []
        self.open = [self.top]

    def group(self, name, explain=""):
        return _Group(self, name, explain)

    def raw(self, n):
        piece = self.data[self.p:self.p + n]
        if len(piece) < n:
            raise ValueError("The telegram is too short")
        self.p += n
        return piece

    def field(self, name, n, explain="", show=None):
        """-> the number. show: function(number) -> text, or a dictionary of names"""
        at, piece = self.p, self.raw(n)
        v = int.from_bytes(piece, "big")
        if isinstance(show, dict):
            text = f"{show.get(v, 'unknown')} (0x{v:0{2 * n}x})"
        elif callable(show):
            text = show(v)
        else:
            text = str(v)
        self.note(name, text, explain, at)
        return v

    def bytes(self, name, n, show, explain=""):
        at, piece = self.p, self.raw(n)
        self.note(name, show(piece), explain, at)
        return piece

    def note(self, name, text, explain, at, end=None):
        node = dict(n=name, v=text, e=explain, at=[at, self.p if end is None else end], sub=[])
        self.open[-1].append(node)
        return node


class _Group:
    def __init__(self, r, name, explain):
        self.r, self.node = r, dict(n=name, v="", e=explain, at=[r.p, r.p], sub=[])
        r.open[-1].append(self.node)

    def __enter__(self):
        self.r.open.append(self.node["sub"])
        return self.node

    def __exit__(self, *_):
        self.r.open.pop()
        self.node["at"][1] = self.r.p


def mac_text(b):
    return b.hex(":")


def ip_text(b):
    return ".".join(map(str, b))


def _hex(n):
    return lambda v: f"0x{v:0{n}x}"


def _uuid(b):
    return str(uuid.UUID(bytes=bytes(b)))


def _name(b):
    return b.decode("ascii", "replace")


_FRAMES = {REQ_ID: "DCP identify request", RES_ID: "DCP identify response", SET_ID: "DCP get or set", ALARM_LOW: "Alarm, low priority"}
_DCP_OPTIONS = {(1, 2): "IP address", (2, 1): "Type of station", (2, 2): "Name of station", (2, 3): "Device ID", (2, 4): "Device role",
                (5, 4): "Response"}
_OPERATIONS = {0: "Connect", 1: "Release", 2: "Read", 3: "Write", 4: "Control"}
_BLOCKS = {0x0101: ("ARBlockReq", "Opens the connection between controller and device. PROFINET calls it application relation (AR)."),
           0x0102: ("IOCRBlockReq", "Describes one cyclic telegram: how long, how often, and what stands where."),
           0x0103: ("AlarmCRBlockReq", "Prepares the way for alarms, which are sent only when something happens."),
           0x0104: ("ExpectedSubmoduleBlockReq", "What the controller expects to find in a slot of the device. The device compares it with what is really there."),
           0x0110: ("IODControlReq", "The controller reports the end of its parameters."),
           0x0112: ("IOXControlReq", "The device reports that it is ready."),
           0x8101: ("ARBlockRes", "The device accepts the connection."), 0x8102: ("IOCRBlockRes", "Confirms a cyclic telegram and its frame ID."),
           0x8103: ("AlarmCRBlockRes", "Confirms the way for alarms."), 0x8110: ("IODControlRes", "Confirms the end of the parameters."),
           0x8112: ("IOXControlRes", "The controller has understood that the device is ready.")}
_COMMANDS = {1: "End of parameters (PrmEnd)", 2: "Application ready", 8: "Done"}
SLOTS = {0: "head of the device", 1: "outputs of the controller", 2: "inputs of the controller"}


def explain(frame, cyclic=None, texts=None):
    """-> (fields, protocol, info). cyclic: the layout of a cyclic telegram; texts: values as text, for its signals"""
    r = _Reader(frame)
    try:
        protocol, info = _ethernet(r, cyclic, texts)
    except (ValueError, IndexError) as e:
        protocol, info = "?", str(e)
    if r.p < len(frame):
        rest = len(frame) - r.p
        r.p = len(frame)
        r.note("Padding", f"{rest} bytes", "Ethernet telegrams have at least 64 bytes, with the checksum at the end. Zeros fill the rest.", len(frame) - rest)
    return r.top, protocol, info


def _ethernet(r, cyclic, texts):
    with r.group("Ethernet", "The outer envelope of every telegram: who gets it, who sent it, and what is inside.") as g:
        dst = r.bytes("Destination", 6, mac_text, "Hardware address (MAC) of the receiver. 01:0e:cf:… reaches all PROFINET stations, ff:ff:ff:ff:ff:ff everybody.")
        src = r.bytes("Source", 6, mac_text, "Hardware address of the sender. 02:… is an address given by software: these stations are simulated.")
        kinds = {PN: "PROFINET", IP4: "IPv4", ARP: "ARP", VLAN: "VLAN tag"}
        kind = r.field("Type", 2, "What follows. 0x8892 is PROFINET: such telegrams use no IP address, so they are quick.", kinds)
        if kind == VLAN:
            r.field("Priority", 2, "Priority 0 to 7 in the upper three bits. Switches send cyclic PROFINET data with priority 6 ahead of other telegrams.",
                    lambda v: f"{v >> 13}, VLAN {v & 0xFFF}")
            kind = r.field("Type", 2, "What follows after the priority.", kinds)
        g["v"] = f"{mac_text(src)} → {mac_text(dst)}"
    if kind == ARP:
        return _arp(r)
    if kind == IP4:
        return _ip(r)
    if kind != PN:
        return "Ethernet", f"Type 0x{kind:04x}"
    with r.group("PROFINET", "The frame ID says at once what kind of PROFINET telegram this is.") as g:
        frame_id = r.field("Frame ID", 2, "0x8000 to 0xbbff: cyclic data. 0xfe01: low alarm. 0xfefd to 0xfeff: names and addresses (DCP).",
                           lambda v: f"0x{v:04x}, {_FRAMES.get(v, 'cyclic data')}")
        g["v"] = _FRAMES.get(frame_id, "cyclic data")
    if frame_id in (REQ_ID, RES_ID, SET_ID):
        return _explain_dcp(r)
    if frame_id == ALARM_LOW:
        return _alarm(r)
    return _cyclic(r, frame_id, cyclic, texts)


def _arp(r):
    with r.group("ARP", "Finds the hardware address that belongs to an IP address."):
        r.field("Hardware", 2, "", {1: "Ethernet"})
        r.field("Protocol", 2, "", {IP4: "IPv4"})
        r.field("Lengths", 2, "Length of a hardware address and of an IP address.", lambda v: f"{v >> 8} and {v & 255} bytes")
        op = r.field("Operation", 2, "", {1: "request", 2: "reply"})
        mac = r.bytes("Sender MAC", 6, mac_text)
        ip = r.bytes("Sender IP", 4, ip_text)
        r.bytes("Target MAC", 6, mac_text, "All zeros in a request: this is what the sender wants to know.")
        target = r.bytes("Target IP", 4, ip_text)
    return "ARP", f"Who has {ip_text(target)}? Tell {ip_text(ip)}" if op == 1 else f"{ip_text(ip)} is at {mac_text(mac)}"


def _ip(r):
    with r.group("IPv4", "Internet protocol. PROFINET uses it only to set up the connection, not for the cyclic data.") as g:
        r.field("Version and length", 1, "", lambda v: f"IPv{v >> 4}, header of {(v & 15) * 4} bytes")
        r.field("Service", 1)
        length = r.field("Length", 2, "Bytes from here to the end, without Ethernet and padding.")
        r.field("Number", 2, "Counts the packets of the sender.")
        r.field("Fragment", 2, "0: the packet is not divided.")
        r.field("Time to live", 1, "Every router counts it down. At 0 the packet is thrown away.")
        r.field("Protocol", 1, "", {17: "UDP"})
        r.field("Checksum", 2, "Protects this header.", _hex(4))
        a, b = r.bytes("Source", 4, ip_text), r.bytes("Destination", 4, ip_text)
        g["v"] = f"{ip_text(a)} → {ip_text(b)}, {length} bytes"
    with r.group("UDP", "Carries single messages between two programs. The ports say which programs."):
        r.field("Source port", 2)
        r.field("Destination port", 2, "34964 (0x8894) is the port of the PROFINET connection manager.")
        r.field("Length", 2)
        r.field("Checksum", 2, "", _hex(4))
    return _rpc(r)


def _rpc(r):
    with r.group("DCE/RPC", "A remote call: \"carry out this function and send me the result\". PROFINET uses it for connecting.") as g:
        r.field("Version", 1)
        kind = r.field("Kind", 1, "", {0: "request", 2: "response"})
        r.field("Flags", 2, "", _hex(4))
        r.bytes("Representation", 3, bytes.hex, "00: numbers with the highest byte first (big endian).")
        r.field("Serial number, high", 1)
        r.bytes("Object", 16, _uuid, "Which device: the last digits are instance, device ID and vendor ID.")
        to = r.bytes("Interface", 16, _uuid, "dea00001: the device carries it out. dea00002: the controller.")
        r.bytes("Activity", 16, _uuid, "Request and response of the same conversation have the same number.")
        r.field("Boot time", 4)
        r.field("Interface version", 4)
        r.field("Sequence number", 4)
        op = r.field("Operation", 2, "", _OPERATIONS)
        r.field("Hints", 4, "", _hex(8))
        r.field("Length of body", 2)
        r.field("Fragment", 2)
        r.field("Protection", 1)
        r.field("Serial number, low", 1)
        g["v"] = f"{_OPERATIONS.get(op, '?')} {'request' if kind == 0 else 'response'}"
    with r.group("PROFINET connection manager", "Here controller and device agree on the connection.") as g:
        if kind == 0:
            r.field("Largest answer", 4, "How many bytes the sender can take as an answer.")
        else:
            r.field("Status", 4, "0: no error.", lambda v: "OK" if v == 0 else f"error 0x{v:08x}")
        length = r.field("Length", 4, "Bytes of all blocks together.")
        r.field("Array size", 4)
        r.field("Array offset", 4)
        r.field("Array length", 4)
        end, names = r.p + length, []
        while r.p < end:
            names.append(_block_fields(r))
        g["v"] = ", ".join(dict.fromkeys(names))
    text = f"{_OPERATIONS.get(op, '?')} {'request' if kind == 0 else 'response'}"
    if op == 4:
        ready = to == CONTROLLER_IFACE
        text = f"Control {'request' if kind == 0 else 'response'}, {'application ready' if ready else 'end of parameters'}"
    return "PNIO-CM", text


def _block_fields(r):
    kind = int.from_bytes(r.data[r.p:r.p + 2], "big")
    name, why = _BLOCKS.get(kind, (f"Block 0x{kind:04x}", ""))
    with r.group(name, why) as g:
        r.field("Block type", 2, "", _hex(4))
        n = r.field("Block length", 2, "Bytes that follow in this block.")
        end = r.p + n
        r.field("Block version", 2, "", lambda v: f"{v >> 8}.{v & 255}")
        if kind in (0x0101, 0x8101):
            r.field("Type of relation", 2, "", {1: "one controller, one device"})
            r.bytes("AR number", 16, _uuid, "Identifies this connection. A new connection gets a new number.")
            r.field("Session key", 2, "Goes up with every new attempt.")
            r.bytes("MAC of the sender", 6, mac_text)
            if kind == 0x0101:
                r.bytes("Object", 16, _uuid)
                r.field("Properties", 4, "Connection is active; the controller sends the parameters.", _hex(8))
                r.field("Longest pause", 2, "If the device is silent for longer while connecting, the controller gives up.", lambda v: f"{v / 10:g} s")
                r.field("Telegram type", 2, "", _hex(4))
                length = r.field("Length of name", 2)
                g["v"] = _name(r.bytes("Name of the controller", length, _name))
            else:
                r.field("Telegram type", 2, "", _hex(4))
        elif kind == 0x0102:
            way = r.field("Direction", 2, "Seen from the controller.", {1: "input, device to controller", 2: "output, controller to device"})
            r.field("Reference", 2)
            r.field("Telegram type", 2, "", _hex(4))
            r.field("Class", 4, "RT class 1: real time by priority, with ordinary switches.", lambda v: f"RT class {(v & 15) - 1 or 1}")
            size = r.field("Data length", 2, "Bytes of data in every telegram, at least 40.")
            r.field("Frame ID", 2, "0xffff: the receiver, here the device, may choose it.", _hex(4))
            clock = r.field("Send clock", 2, "In units of 31.25 µs. 32 makes 1 ms.", lambda v: f"{v} = {v / 32:g} ms")
            ratio = r.field("Reduction ratio", 2, "Only every n-th send clock has a telegram. Send clock × ratio = update time.")
            r.field("Phase", 2, "In which of these clocks it is sent.")
            r.field("Sequence", 2)
            r.field("Offset in the clock", 4, "0xffffffff: as soon as possible.", _hex(8))
            dog = r.field("Watchdog factor", 2, "After this many missing telegrams the receiver ends the connection.",
                          lambda v: f"{v} × {clock * ratio / 32:g} ms = {v * clock * ratio / 32:g} ms")
            r.field("Data hold factor", 2, "For this long the receiver keeps the last values.")
            r.field("Priority", 2, "", lambda v: f"{v >> 13}")
            r.bytes("Multicast address", 6, mac_text)
            for _ in range(r.field("Profiles", 2)):
                r.field("Profile (API)", 4)
                for title in ("Data at", "Consumer status at"):
                    for _ in range(r.field("Entries: " + title.lower(), 2)):
                        at = r.p
                        slot, sub, off = struct.unpack(">HHH", r.raw(6))
                        r.note(title, f"slot {slot}.{sub}: byte {off}", f"Slot {slot} is the {SLOTS.get(slot, 'module')}.", at)
            g["v"] = f"{'input' if way == 1 else 'output'}, {size} bytes every {clock * ratio / 32:g} ms, watchdog {dog}"
        elif kind == 0x0103:
            r.field("Type", 2, "", {1: "alarm"})
            r.field("Telegram type", 2, "", _hex(4))
            r.field("Properties", 4, "", _hex(8))
            r.field("Timeout", 2, "In units of 100 ms.")
            r.field("Repetitions", 2)
            r.field("Reference", 2)
            r.field("Longest alarm", 2, "Bytes.")
            r.field("Priority, high alarm", 2, "", lambda v: str(v >> 13))
            r.field("Priority, low alarm", 2, "", lambda v: str(v >> 13))
        elif kind == 0x0104:
            for _ in range(r.field("Profiles", 2)):
                r.field("Profile (API)", 4)
                slot = r.field("Slot", 2, "The place of a module in the device.", lambda v: f"{v}, {SLOTS.get(v, 'module')}")
                r.field("Module ID", 4, "The type of the module. It must be the one in the device.", _hex(8))
                r.field("Properties", 2)
                for _ in range(r.field("Submodules", 2)):
                    r.field("Subslot", 2)
                    r.field("Submodule ID", 4, "", _hex(8))
                    r.field("Properties", 2, "", {0: "no data", 1: "input", 2: "output", 3: "input and output"})
                    r.field("Data description", 2, "", {1: "input", 2: "output"})
                    size = r.field("Data length", 2, "Bytes of the signals in this slot.")
                    r.field("Length of IOPS", 1)
                    r.field("Length of IOCS", 1)
                g["v"] = f"slot {slot}, {size} bytes"
        elif kind == 0x8102:
            way = r.field("Direction", 2, "", {1: "input", 2: "output"})
            r.field("Reference", 2)
            number = r.field("Frame ID", 2, "The cyclic telegram has this number from now on.", _hex(4))
            g["v"] = f"{'input' if way == 1 else 'output'}: 0x{number:04x}"
        elif kind == 0x8103:
            r.field("Type", 2, "", {1: "alarm"})
            r.field("Reference", 2)
            r.field("Longest alarm", 2, "Bytes.")
        elif kind & 0x7FFF in (0x0110, 0x0112):
            r.field("Reserved", 2)
            r.bytes("AR number", 16, _uuid, "Identifies the connection, as in the connect request.")
            r.field("Session key", 2)
            r.field("Alarm number", 2)
            command = r.field("Command", 2, "", _COMMANDS)
            r.field("Properties", 2)
            g["v"] = _COMMANDS.get(command, "")
        if r.p < end:
            r.bytes("Content", end - r.p, bytes.hex)
    return name


def _explain_dcp(r):
    with r.group("DCP", "Discovery and configuration protocol: finds stations by their name and gives them an IP address."):
        service = r.field("Service", 1, "", {3: "get", 4: "set", 5: "identify"})
        kind = r.field("Kind", 1, "", {0: "request", 1: "response"})
        xid = r.field("Transaction", 4, "The response has the same number as its request.", _hex(8))
        r.field("Response delay", 2, "With many devices, each one waits a little, so that not all answer at once.")
        length = r.field("Length", 2, "Bytes of the blocks below.")
        end, found = r.p + length, {}
        while r.p < end:
            option, sub, n = r.data[r.p], r.data[r.p + 1], int.from_bytes(r.data[r.p + 2:r.p + 4], "big")
            title = _DCP_OPTIONS.get((option, sub), f"Block {option}.{sub}")
            with r.group(title) as g:
                r.field("Option", 2, "Which information this is.", lambda v: f"{v >> 8}.{v & 255}")
                r.field("Length", 2)
                if (service, kind) in ((5, 1), (4, 0)):
                    ip = (option, sub) == (1, 2)
                    r.field("Block info", 2, ("1: the station has an IP address. 0: it has none." if kind else "0: use it until the next power off.") if ip else "")
                    n -= 2
                if (option, sub) == (1, 2):
                    found[title] = r.bytes("IP address", 4, ip_text, "" if kind == 0 else "0.0.0.0: no address yet. The controller will give it one.")
                    r.bytes("Network mask", 4, ip_text)
                    r.bytes("Router", 4, ip_text, "0.0.0.0: no router.")
                    g["v"] = ip_text(found[title])
                elif (option, sub) == (2, 3):
                    r.field("Vendor ID", 2, "Every manufacturer has its number. 0xffff belongs to nobody: this station is simulated.", _hex(4))
                    r.field("Device ID", 2, "", _hex(4))
                elif (option, sub) == (2, 4):
                    r.field("Role", 1, "", {1: "IO device", 2: "IO controller"})
                    r.field("Reserved", 1)
                elif (option, sub) == (5, 4):
                    r.field("Answers to option", 2, "", lambda v: f"{v >> 8}.{v & 255}")
                    g["v"] = "OK" if r.field("Error", 1, "0: carried out.") == 0 else "error"
                else:
                    found[title] = r.bytes(title, n, _name, "PROFINET recognizes a device by this name, not by its IP address. "
                                           "After replacing a device, the new one only needs the same name." if (option, sub) == (2, 2) else "")
                    g["v"] = _name(found[title])
                if n % 2:
                    r.field("Padding", 1, "Every block has an even length.")
    name, ip = found.get("Name of station"), found.get("IP address")
    if service == 5:
        text = f"Identify request, name \"{_name(name)}\"" if kind == 0 else f"Identify response, name \"{_name(name)}\", IP {ip_text(ip)}"
    else:
        text = f"Set request, IP {ip_text(ip)}" if kind == 0 else "Set response, OK"
    return "PN-DCP", f"{text}, Xid 0x{xid:x}"


def _alarm(r):
    with r.group("Alarm", "Sent only when something happens."):
        r.field("To endpoint", 2)
        r.field("From endpoint", 2)
        r.field("Kind", 1, "", lambda v: {1: "data", 3: "acknowledgement", 4: "error"}.get(v & 15, "?"))
        r.field("Flags", 1, "", _hex(2))
        r.field("Send number", 2, "", _hex(4))
        r.field("Acknowledges", 2, "", _hex(4))
        r.field("Length", 2)
        code = r.field("Status", 4, "0xcf81fd05: the receiver got no cyclic telegram within the watchdog time, so it ends the connection.", _hex(8))
    return "PNIO-AL", "Error: watchdog expired, connection ended" if code == 0xCF81FD05 else f"Alarm, status 0x{code:08x}"


def _cyclic(r, frame_id, cyclic, texts):
    end = len(r.data) - 4
    if cyclic is None:
        r.bytes("Data", end - r.p, bytes.hex)
    else:
        base, k = r.p, 0
        with r.group("Data", "The signals. Both sides know from the connect request what stands where, so the telegram holds only values.") as g:
            for at, n, what, slot in cyclic.parts:
                if what == "data":
                    for (source, goal, ts), (off, bit), text in zip(cyclic.area.signals, cyclic.area.places, texts):
                        place = base + at + off
                        r.note(source, text, f"{ts.split(':')[-1]}" + (f", bit {bit} of this byte" if bit is not None else ", highest byte first")
                               + f". The receiver writes it to {goal}.", place, place + (size_of(ts) or 1))
                        k += 1
                    r.p = base + at + n
                else:
                    r.p = base + at
                    good = {GOOD: "good", BAD_CONTROLLER: "bad, reported by the controller", BAD_DEVICE: "bad, reported by the device"}
                    r.field(f"{what} of slot {slot}", 1, f"Slot {slot} is the {SLOTS[slot]}. " + (
                        "Provider status: does the sender vouch for its data? With \"bad\" the receiver uses 0 instead." if what == "IOPS" else
                        "Consumer status: can the sender use the data it receives for this slot?"), good)
            if r.p < end:
                at, r.p = r.p, end
                r.note("Padding", f"{end - at} bytes", "Cyclic data has at least 40 bytes.", at)
            g["v"] = f"{k} signal{'s' if k != 1 else ''}"
    with r.group("Status", "The end of every cyclic telegram.") as g:
        count = r.field("Cycle counter", 2, "Counts in units of 31.25 µs. The receiver sees from it whether a telegram is new.", lambda v: f"{v} = {v / 32:g} ms")
        bits = ((0x01, "primary", "backup"), (0x04, "data valid", "data not valid"), (0x10, "PLC in RUN", "PLC in STOP"), (0x20, "no problem", "problem"))
        words = lambda v: ", ".join(a if v & m else b for m, a, b in bits)      # noqa: E731
        status = r.field("Data status", 1, "Bit 0: primary connection. Bit 2: data valid. Bit 4: the sender is in RUN. Bit 5: no problem.",
                         lambda v: f"0x{v:02x}: {words(v)}")
        r.field("Transfer status", 1, "0: sent without error.")
        g["v"] = words(status)
    return "PNIO", f"RTC1, ID 0x{frame_id:04x}, cycle {count} ({words(status)})"

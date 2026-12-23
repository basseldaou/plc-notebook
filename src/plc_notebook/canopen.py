"""CAN telegrams and what CANopen puts into them: build them, answer as a node does, and explain every byte.

A telegram is stored as Linux and Wireshark store it (SocketCAN): 4 bytes identifier, 1 byte length, 3 bytes always 0,
then up to 8 bytes of data. What only exists on the cable (checksum, stuff bits, confirmation) is calculated by wire().
"""
import struct
from functools import lru_cache

from .wire import Area, Reader, hexa, signal_fields, size_of

NMT, SYNC, EMCY, SDO_ANSWER, SDO_ORDER, BEAT = 0x000, 0x080, 0x080, 0x580, 0x600, 0x700
RPDO, TPDO = (0x200, 0x300, 0x400, 0x500), (0x180, 0x280, 0x380, 0x480)      # + node; seen from the node: receive, transmit
BOOT, STOPPED, OP, PREOP = 0x00, 0x04, 0x05, 0x7F
STATES = {BOOT: "boot-up", STOPPED: "STOPPED", OP: "OPERATIONAL", PREOP: "PRE-OPERATIONAL"}
START, STOP, ENTER_PREOP, RESET_NODE, RESET_COMM = 0x01, 0x02, 0x80, 0x81, 0x82
COMMANDS = {START: "start", STOP: "stop", ENTER_PREOP: "enter PRE-OPERATIONAL", RESET_NODE: "reset node", RESET_COMM: "reset communication"}
OK, PLC_STOPPED, NO_BEAT = 0x0000, 0x6200, 0x8130
ERRORS = {OK: "no error any more", PLC_STOPPED: "user program not running", NO_BEAT: "heartbeat of the manager is missing"}
OFF, NO_REMOTE = 1 << 31, 1 << 30                    # bits in the identifier of a PDO: switched off, cannot be asked for
RECEIVED, SENT = 0x2000, 0x2001                      # objects of the signals; 2000 to 5FFF belong to the manufacturer
NO_ACK = 0x20000020                                  # SocketCAN: error message, nobody has confirmed
LENGTHS = {1000: 25, 800: 50, 500: 100, 250: 250, 125: 500, 50: 1000}        # kbit/s: metres of cable
OBJECTS = {0x1000: "device type", 0x1016: "heartbeat to watch", 0x1017: "own heartbeat time", 0x1018: "identity"}
ABORTS = {0x05040001: "unknown command", 0x06010002: "this object can only be read", 0x06020000: "this object does not exist",
          0x06070010: "the length does not fit"}


# ── the telegram ─────────────────────────────────────────────────────────────
def build(ident, data=b""):
    return struct.pack(">IB3x", ident, len(data)) + bytes(data)


def parse(frame):
    """-> (identifier, data)"""
    ident, n = struct.unpack_from(">IB", frame)
    return ident, frame[8:8 + n]


def checksum(bits):
    """CRC-15 of CAN"""
    crc = 0
    for b in bits:
        crc = (crc << 1 ^ (0x4599 if b ^ crc >> 14 & 1 else 0)) & 0x7FFF
    return crc


@lru_cache(4096)
def wire(frame):
    """-> (checksum, stuff bits, all bits on the cable with the pause behind it)"""
    ident, data = parse(frame)
    bits = [int(b) for b in f"0{ident & 0x7FF:011b}000{len(data):04b}" + "".join(f"{b:08b}" for b in data)]
    crc = checksum(bits)
    stuffed, last, run = 0, None, 0
    for b in bits + [crc >> k & 1 for k in range(14, -1, -1)]:
        run = run + 1 if b == last else 1
        last = b
        if run == 5:                                 # five equal bits: the sender adds one of the other kind, which also counts
            stuffed, last, run = stuffed + 1, 1 - b, 1
    return crc, stuffed, 47 + 8 * len(data) + stuffed


def longest(n):
    """Most bits that a telegram with n bytes of data can have"""
    return 47 + 8 * n + (33 + 8 * n) // 4


# ── signals in PDOs ──────────────────────────────────────────────────────────
class Pdo:
    """One telegram with signals. The bytes with BOOLs and every other signal are objects of the node."""

    def __init__(self, out, number, node, signals, first, sub):
        self.out, self.number, self.first = out, number, first          # out: from the manager to the node
        self.name = f"{'RPDO' if out else 'TPDO'} {number + 1}"
        self.cob = (RPDO if out else TPDO)[min(number, 3)] + node
        self.area = Area(signals, "little")
        sizes = {at: size_of(s[2]) or 1 for (at, _), s in zip(self.area.places, signals)}
        self.objects = [((RECEIVED if out else SENT) << 16 | sub + k << 8 | 8 * n) for k, n in enumerate(sizes.values())]

    def setup(self):
        """[(index, subindex, bytes, value)]: the order which CiA 301 prescribes"""
        about, content = (0x1400 if self.out else 0x1800) + self.number, (0x1600 if self.out else 0x1A00) + self.number
        cob = self.cob | (0 if self.out else NO_REMOTE)
        return [(about, 1, 4, cob | OFF), (about, 2, 1, 1), (content, 0, 1, 0), *((content, k, 4, o) for k, o in enumerate(self.objects, 1)),
                (content, 0, 1, len(self.objects)), (about, 1, 4, cob)]


def pdos(out, node, signals):
    """As many PDOs as the signals need, 8 bytes each"""
    found, rows, first, sub = [], [], 0, 1

    def close():
        nonlocal rows, first, sub
        if rows:
            found.append(Pdo(out, len(found), node, rows, first, sub))
            first, sub, rows = first + len(rows), sub + len(found[-1].objects), []
    for s in signals:
        if Area(rows + [s], "little").size > 8:
            close()
        rows.append(s)
    close()
    return found


# ── the object dictionary of a node ──────────────────────────────────────────
class Dictionary:
    """The settings of a node, by index and subindex. The manager reads and writes them through SDO."""

    def __init__(self, node):
        u32 = lambda v: v.to_bytes(4, "little")      # noqa: E731
        self.fixed = {(0x1000, 0): u32(0), (0x1018, 0): b"\1", (0x1018, 1): u32(0)}
        self.values = {(0x1016, 0): b"\1", (0x1016, 1): u32(0), (0x1017, 0): bytes(2)}
        for k in range(4):
            for about, content, cob in ((0x1400, 0x1600, RPDO[k] + node | OFF), (0x1800, 0x1A00, TPDO[k] + node | OFF | NO_REMOTE)):
                self.values.update({(about + k, 1): u32(cob), (about + k, 2): b"\1", (content + k, 0): b"\0"})
                self.values.update({(content + k, sub): u32(0) for sub in range(1, 9)})
        self.fixed[0x1016, 0] = self.values.pop((0x1016, 0))

    def number(self, index, sub=0):
        return int.from_bytes(self.values[index, sub], "little")

    def answer(self, order):
        """8 bytes from the manager -> 8 bytes back"""
        order = bytes(order).ljust(8, b"\0")
        key, cmd = (int.from_bytes(order[1:3], "little"), order[3]), order[0]
        abort = lambda code: b"\x80" + order[1:4] + code.to_bytes(4, "little")      # noqa: E731
        old = self.values.get(key, self.fixed.get(key))
        if cmd != 0x40 and cmd & 0xF3 != 0x23:
            return abort(0x05040001)
        if old is None:
            return abort(0x06020000)
        if cmd == 0x40:
            return bytes([0x43 | 4 - len(old) << 2]) + order[1:4] + old.ljust(4, b"\0")
        if key in self.fixed:
            return abort(0x06010002)
        n = 4 - (cmd >> 2 & 3)
        if n != len(old):
            return abort(0x06070010)
        self.values[key] = order[4:4 + n]
        return b"\x60" + order[1:4] + bytes(4)

    def pdo(self, out, ident=None):
        """Numbers of the PDOs that are switched on, or the number of the one with this identifier (or None)"""
        on = {}
        for k in range(4):
            cob = self.number((0x1400 if out else 0x1800) + k, 1)
            if not cob & OFF and self.number((0x1600 if out else 0x1A00) + k):
                on[cob & 0x7FF] = k
        return on.get(ident) if ident is not None else list(on.values())


def write_order(index, sub, n, value):
    return struct.pack("<BHB", 0x23 | 4 - n << 2, index, sub) + value.to_bytes(4, "little")


def read_order(index, sub):
    return struct.pack("<BHB4x", 0x40, index, sub)


# ── explaining ───────────────────────────────────────────────────────────────
def function_of(ident):
    """-> (short name, number of the node or 0)"""
    code, node = ident & 0x780, ident & 0x7F
    if ident >= 0x800:
        return "CAN", 0
    if ident == NMT:
        return "NMT", 0
    if code == SYNC:
        return ("EMCY", node) if node else ("SYNC", 0)
    if node:
        for bases, name in ((TPDO, "TPDO"), (RPDO, "RPDO")):
            if code in bases:
                return f"{name} {bases.index(code) + 1}", node
        if code in (SDO_ANSWER, SDO_ORDER):
            return "SDO", node
        if code == BEAT:
            return "HB", node
    return "CAN", 0


def protocol_of(ident):
    name = function_of(ident)[0]
    return "PDO" if name[1:4] == "PDO" else name


def node_text(node, names):
    return f"node {node}" + (f" ({names[node]})" if node in names else "")


def object_text(index, sub):
    if index & 0xF9FC in (0x1000, 0x1800) and 0x1400 <= index < 0x1C00:
        name = f"{'RPDO' if index < 0x1800 else 'TPDO'} {(index & 0x1FF) + 1}"
        if index & 0x200:
            return f"{name}, " + (f"content {sub}" if sub else "number of contents")
        return f"{name}, " + {1: "identifier", 2: "when"}.get(sub, f"part {sub}")
    if index in (RECEIVED, SENT):
        return f"signal {sub}"
    return "vendor" if (index, sub) == (0x1018, 1) else OBJECTS.get(index, "unknown object")


def value_text(index, sub, v, names):
    """What the value of an object means"""
    if index == 0x1016 and sub:
        return f"{node_text(v >> 16 & 0xFF, names)}, at most {v & 0xFFFF} ms"
    if index == 0x1017:
        return f"every {v} ms"
    if 0x1400 <= index < 0x1C00:
        if index & 0x200:
            return f"object 0x{v >> 16:04x}:{v >> 8 & 0xFF}, {v & 0xFF} bits" if sub else str(v)
        if sub == 1:
            return f"0x{v & 0x7FF:03x}, {'off' if v & OFF else 'on'}"
        if sub == 2:
            return "with every SYNC" if v == 1 else str(v)
    return f"0x{v:08x}" if index in (0x1000, 0x1018) else str(v)


def say(frame, names):
    """One line for the list of telegrams"""
    ident, data = parse(frame)
    name, node = function_of(ident)
    who = node_text(node, names)
    try:
        if ident == NO_ACK:
            return "Nobody has confirmed the telegram: no other node on the bus"
        if name == "NMT":
            return f"NMT {COMMANDS.get(data[0], 'unknown command')}: {node_text(data[1], names) if data[1] else 'all nodes'}"
        if name == "SYNC":
            return "SYNC"
        if name == "HB":
            return f"Boot-up of {who}" if data[0] == BOOT else f"Heartbeat of {who}: {STATES.get(data[0] & 0x7F, 'unknown state')}"
        if name == "EMCY":
            code = int.from_bytes(data[:2], "little")
            return f"Emergency of {who}, 0x{code:04x}: {ERRORS.get(code, 'unknown error')}"
        if name == "SDO":
            index, sub, value = int.from_bytes(data[1:3], "little"), data[3], int.from_bytes(data[4:8], "little")
            what, text = f"0x{index:04x}:{sub} {object_text(index, sub)}", value_text(index, sub, value, names)
            if data[0] == 0x80:
                return f"SDO refused {what}: {ABORTS.get(value, 'unknown reason')}"
            if ident & 0x780 == SDO_ORDER:
                return f"SDO read {what}" if data[0] == 0x40 else f"SDO write {what} = {text}"
            return f"SDO done {what}" if data[0] == 0x60 else f"SDO answer {what} = {text}"
    except IndexError:
        return "broken telegram"
    return f"{name} of {who}" if node else f"0x{ident:03x}"


def explain(frame, pdo=None, others=(), bitrate=250, names=None, fmt=lambda v, ts: str(v)):
    """-> fields. pdo: the Pdo, if it is one. others: identifiers that wanted to send at the same time"""
    r, names = Reader(frame), names or {}
    try:
        with r.group("CAN", "What CAN itself knows: a number and up to 8 bytes. It has no address of a sender or receiver: every node hears every telegram.") as g:
            ident = r.field("Identifier", 4, "11 bits. It says what the telegram is about, and at the same time how important it is: the lowest number goes first."
                            if frame[0] < 0x20 else "Not a telegram from the cable, but a message of the CAN chip. Bit 29 marks it as an error, bit 5 means: not confirmed.",
                            hexa(3))
            n = r.field("Length", 1, "Number of data bytes, at most 8.")
            r.bytes("Reserved", 3, bytes.hex, "Always 0. These bytes are only in the file, not on the cable.")
            g["v"] = f"0x{ident:03x}, {n} bytes"
        r.order = "little"
        if ident < 0x800:
            _canopen(r, ident, n, pdo, names, fmt)
            _on_the_wire(r, frame, others, bitrate)
        elif n:
            r.bytes("Details", n, bytes.hex, "Further details of the error. Here all 0.")
    except (ValueError, IndexError, KeyError, struct.error) as e:
        r.open = [r.top]
        at, r.p = r.p, len(frame)
        r.note("Broken telegram", str(e), "The bytes do not fit the protocol.", at)
    return r.top


def _on_the_wire(r, frame, others, bitrate):
    """These do not stand in the stored bytes, so they have no place there."""
    crc, stuffed, bits = wire(frame)
    with r.group("On the cable", "The CAN chips add all this by themselves. A program and Wireshark do not see it.") as g:
        def note(*texts):
            r.note(*texts, 0, 0)
        note("Arbitration", "has won against " + ", ".join(f"0x{i:03x}" for i in others) if others else "nobody else wanted to send",
             "If several nodes start at the same moment, they compare bit by bit. A 0 overrides a 1 on the cable, so the lowest number wins. The others wait and lose nothing.")
        note("Checksum", f"0x{crc:04x}", "15 bits. If a single node finds an error, it destroys the telegram for all, and the sender repeats it.")
        note("Stuff bits", str(stuffed), "After five equal bits the sender adds one of the other kind. The receivers use the change to keep their clocks in step, and remove it.")
        note("Confirmation", "yes", "Every node that has read the telegram without error writes a 0 into this bit. The sender only learns that somebody has heard it, not who.")
        note("Duration", f"{bits} bits = {bits / bitrate:.3f} ms", f"At {bitrate} kbit/s, with the pause of 3 bits behind it.")
        g["v"] = f"{bits} bits"
        g["at"] = [0, 0]
    r.top[-1]["at"] = [0, 0]


def _canopen(r, ident, n, pdo, names, fmt):
    name, node = function_of(ident)
    what = {"NMT": "Network management. Only the manager sends it.", "SYNC": "The common beat for all nodes.", "EMCY": "A node reports an error by itself.",
            "SDO": "Settings: one object is read or written, and every order is answered.", "HB": "A sign of life.",
            "CAN": "Not used by CANopen here."}.get(name, "Process data: only signals, no overhead. What they mean was agreed at the start.")
    with r.group("CANopen", what) as g:
        g["v"] = name
        r.note("Function", name, "The upper 4 bits of the identifier. CANopen gives a fixed range to every task, the important ones the lowest numbers.", 0, 4)
        if node:
            r.note("Node", node_text(node, names)[5:], "The lower 7 bits of the identifier: whom the telegram is about.", 0, 4)
        end = r.p + n
        if name == "NMT":
            r.field("Command", 1, "Changes the state of the nodes.", COMMANDS)
            r.field("Node", 1, "Who has to obey. 0 means all nodes.", lambda v: node_text(v, names) if v else "all nodes")
        elif name == "HB":
            r.field("State", 1, "0 is sent once after switching on. 127: can be set up. 5: exchanges signals.",
                    lambda v: f"{STATES.get(v & 0x7F, 'unknown')} ({v})")
        elif name == "EMCY":
            r.field("Error code", 2, "CANopen has a list of codes. 0 means: the errors are gone.", lambda v: f"0x{v:04x}, {ERRORS.get(v, 'unknown')}")
            r.field("Error register", 1, "Bit 0: there is an error. Bit 4: it concerns the communication.", hexa(2))
            r.bytes("Manufacturer", 5, bytes.hex, "Free for the manufacturer of the node. Not used here.")
        elif name == "SDO":
            _sdo(r, ident & 0x780 == SDO_ORDER, names)
        elif pdo is not None and pdo.area.size == n:
            values = pdo.area.unpack(r.data[r.p:end])
            signal_fields(r, pdo.area, r.p, [fmt(v, s[2]) for v, s in zip(values, pdo.area.signals)])
            r.p = end
        if r.p < end:
            r.bytes("Data", end - r.p, bytes.hex)


def _sdo(r, order, names):
    raw, index, sub = r.data[r.p], int.from_bytes(r.data[r.p + 1:r.p + 3], "little"), r.data[r.p + 3]
    n = 4 - (raw >> 2 & 3) if raw & 3 == 3 else 0
    text = "abort" if raw == 0x80 else (f"write {n} bytes" if n else "read") if order else (f"answer with {n} bytes" if n else "done")
    r.field("Command", 1, "Read or write, and how many of the 4 data bytes count.", lambda v: f"{text} (0x{v:02x})")
    r.field("Index", 2, "Which object. Every CANopen device has a dictionary of its settings. 1000 to 1FFF have the same meaning in all devices.", hexa(4))
    r.field("Subindex", 1, "Which part of the object.", lambda v: f"{v}, {object_text(index, v)}")
    if raw == 0x80:
        r.field("Reason", 4, "Why the node refuses.", lambda v: f"0x{v:08x}, {ABORTS.get(v, 'unknown')}")
    elif n:
        hint = {0x1016: "Whose heartbeat the node watches, and for how long it may be missing.", 0x1017: "How often the node sends its heartbeat.",
                0x1000: "0 means: no standard device profile.", 0x1018: "Number of the manufacturer. 0 belongs to nobody."}.get(index)
        if hint is None and 0x1400 <= index < 0x1C00:
            hint = ("Which object stands at this place of the telegram, and how many bits it has." if sub else "How many objects the telegram holds. 0 while it is being changed.") \
                if index & 0x200 else "Identifier of the telegram. Bit 31 switches it off." + (" Bit 30: nobody can ask for it." if index >= 0x1800 else "") if sub == 1 \
                else "1: the values are taken and sent with every SYNC."
        r.field("Value", n, hint or "", lambda v: value_text(index, sub, v, names))
        if n < 4:
            r.bytes("Not used", 4 - n, bytes.hex, "An SDO always has 8 bytes.")
    else:
        r.bytes("Not used", 4, bytes.hex, "An SDO always has 8 bytes.")

"""What all protocols share: signals as bytes, and a reader that explains bytes."""
import struct
import uuid

from .engine.library import PRIM_INT

IP4, ARP = 0x0800, 0x0806                            # types of Ethernet telegrams
BROADCAST = b"\xff" * 6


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
    """Signals that travel together. BOOLs next to each other share a byte.

    order: "big" for PROFINET (highest byte first), "little" for EtherCAT.
    """

    def __init__(self, signals, order="big"):
        self.order, self.mark = order, ">" if order == "big" else "<"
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
                struct.pack_into(self.mark + ("f" if ts == "REAL" else "d"), out, at, v)
            else:
                n = size_of(ts)
                if ts == "TIME":                     # 32 bits of milliseconds
                    v = max(-2**31, min(2**31 - 1, v))
                out[at:at + n] = (v & (1 << 8 * n) - 1).to_bytes(n, self.order)
        return bytes(out)

    def unpack(self, data):
        values = []
        for (_, _, ts), (at, bit) in zip(self.signals, self.places):
            if bit is not None:
                values.append(bool(data[at] >> bit & 1))
            elif ts in ("REAL", "LREAL"):
                values.append(struct.unpack_from(self.mark + ("f" if ts == "REAL" else "d"), data, at)[0])
            else:
                signed = ts not in PRIM_INT or PRIM_INT[ts][0] < 0
                values.append(int.from_bytes(data[at:at + size_of(ts)], self.order, signed=signed))
        return values

    def zeros(self):
        return [False if ts == "BOOL" else 0.0 if ts in ("REAL", "LREAL") else 0 for _, _, ts in self.signals]


# ── explaining ───────────────────────────────────────────────────────────────
class Reader:
    """Walks through the bytes. Every field becomes {n: name, v: value, e: explanation, at: [first, end], sub: [...]}."""

    def __init__(self, data):
        self.data, self.p, self.top, self.order = data, 0, [], "big"
        self.open = [self.top]

    def group(self, name, explain=""):
        return Group(self, name, explain)

    def raw(self, n):
        piece = self.data[self.p:self.p + n]
        if len(piece) < n:
            raise ValueError("The telegram is too short")
        self.p += n
        return piece

    def field(self, name, n, explain="", show=None):
        """-> the number. show: function(number) -> text, or a dictionary of names"""
        at, piece = self.p, self.raw(n)
        v = int.from_bytes(piece, self.order)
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


class Group:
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


def hexa(n):
    return lambda v: f"0x{v:0{n}x}"


def uuid_text(b):
    return str(uuid.UUID(bytes=bytes(b)))


def name_text(b):
    return b.decode("ascii", "replace")


def signal_fields(r, area, base, texts):
    """The signals of an area as fields. base: where the area starts in the telegram"""
    first = f"{'highest' if area.order == 'big' else 'lowest'} byte first"
    for (source, goal, ts), (off, bit), text in zip(area.signals, area.places, texts):
        place = base + off
        r.note(source, text, ts.split(":")[-1] + (f", bit {bit} of this byte" if bit is not None else f", {first}")
               + f". The receiver writes it to {goal}.", place, place + (size_of(ts) or 1))


# ── Ethernet and IP ──────────────────────────────────────────────────────────
def pad(frame):
    return frame + bytes(max(0, 60 - len(frame)))


def arp(dst, src, asks, src_ip, dst_ip):
    return pad((BROADCAST if asks else dst) + src + struct.pack(">HHHBBH", ARP, 1, IP4, 6, 4, 1 if asks else 2)
               + src + src_ip + (bytes(6) if asks else dst) + dst_ip)


def checksum(data):
    """The checksum of IP, UDP and TCP"""
    data += bytes(len(data) % 2)
    total = sum(struct.unpack(f">{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def arp_fields(r):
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

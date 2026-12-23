"""Modbus TCP telegrams: build them, answer as a server does, and explain every byte."""
import struct
from collections import namedtuple

from .wire import (ARP, IP4, Area, Reader, arp_fields, checksum, hexa, ip_text, mac_text, pad)

PORT = 502
FIN, SYN, RST, PSH, ACK = 1, 2, 4, 8, 16
FLAGS = {SYN: "SYN", FIN: "FIN", RST: "RST", PSH: "PSH", ACK: "ACK"}
WINDOW, MSS = 64240, 1460
READ_COILS, READ_INPUTS, READ_HOLDING, READ_REGISTERS, WRITE_COIL, WRITE_REGISTER, WRITE_COILS, WRITE_HOLDING = 1, 2, 3, 4, 5, 6, 15, 16
FUNCTIONS = {READ_COILS: "read coils", READ_INPUTS: "read discrete inputs", READ_HOLDING: "read holding registers", READ_REGISTERS: "read input registers",
             WRITE_COIL: "write one coil", WRITE_REGISTER: "write one register", WRITE_COILS: "write coils", WRITE_HOLDING: "write holding registers"}
ERRORS = {1: "unknown function", 2: "unknown address", 3: "wrong value", 4: "device failure"}
MAX_READ = {READ_COILS: 2000, READ_INPUTS: 2000, READ_HOLDING: 125, READ_REGISTERS: 125}
MAX_WRITE = {WRITE_COILS: 1968, WRITE_HOLDING: 123}
# The four tables of every Modbus device: name -> (what one entry is called, first number in many manuals)
TABLES = {"coils": ("coil", 1), "inputs": ("discrete input", 10001), "registers": ("input register", 30001), "holding": ("holding register", 40001)}
TABLE_OF = {READ_COILS: "coils", READ_INPUTS: "inputs", READ_HOLDING: "holding", READ_REGISTERS: "registers",
            WRITE_COIL: "coils", WRITE_REGISTER: "holding", WRITE_COILS: "coils", WRITE_HOLDING: "holding"}
Segment = namedtuple("Segment", "source target seq ack flags payload")


# ── signals in tables ────────────────────────────────────────────────────────
class Table:
    """The signals that stand in one of the four tables, without gaps from address 0."""

    def __init__(self, name, signals):
        self.name, self.bits = name, name in ("coils", "inputs")
        self.order = [k for k, s in enumerate(signals) if (s[2] == "BOOL") == self.bits]        # places in the list of all signals
        self.signals = [signals[k] for k in self.order]
        self.areas = [Area([s]) for s in self.signals]
        self.places, self.size = [], 0               # (first address, number of entries)
        for a in self.areas:
            n = 1 if self.bits else (a.size + 1) // 2
            self.places.append((self.size, n))
            self.size += n

    def pack(self, values):
        """Values of all signals -> entries"""
        if self.bits:
            return [int(bool(values[k])) for k in self.order]
        out = []
        for k, area in zip(self.order, self.areas):
            data = area.pack([values[k]])
            if len(data) % 2:                        # 8 bits in a register of 16: keep the sign
                data = (b"\xff" if isinstance(values[k], int) and values[k] < 0 else b"\0") + data
            out += struct.unpack(f">{len(data) // 2}H", data)
        return out

    def unpack(self, entries):
        """Entries -> values of the own signals"""
        if self.bits:
            return [bool(v) for v in entries]
        return [area.unpack(struct.pack(f">{n}H", *entries[at:at + n])[-area.size:])[0] for area, (at, n) in zip(self.areas, self.places)]

    def place(self, k):
        """Where the signal number k of all stands, or None"""
        if k not in self.order:
            return None
        at, n = self.places[self.order.index(k)]
        return f"{TABLES[self.name][0]} {at}" + (f" to {at + n - 1}" if n > 1 else "")


# ── building ─────────────────────────────────────────────────────────────────
def tcp(a, b, source, target, seq, ack, flags, payload, number):
    """a, b: stations with mac and ip"""
    options = struct.pack(">BBH", 2, 4, MSS) if flags & SYN else b""
    n = 20 + len(options)
    head = struct.pack(">HHIIBBHHH", source, target, seq, ack, n // 4 << 4, flags, WINDOW, 0, 0) + options
    check = checksum(a.ip + b.ip + struct.pack(">HH", 6, n + len(payload)) + head + payload)
    ip = struct.pack(">BBHHHBBH", 0x45, 0, 20 + n + len(payload), number & 0xFFFF, 0x4000, 64, 6, 0) + a.ip + b.ip
    ip = ip[:10] + struct.pack(">H", checksum(ip)) + ip[12:]
    return pad(b.mac + a.mac + struct.pack(">H", IP4) + ip + head[:16] + struct.pack(">H", check) + head[18:] + payload)


def parse(frame):
    """-> Segment, or None if it is not TCP"""
    if frame[12:14] != struct.pack(">H", IP4) or frame[23] != 6:
        return None
    end = 14 + int.from_bytes(frame[16:18], "big")
    source, target, seq, ack, size, flags = struct.unpack_from(">HHIIBB", frame, 34)
    return Segment(source, target, seq, ack, flags, frame[34 + (size >> 4) * 4:end])


def wrap(number, unit, pdu):
    return struct.pack(">HHHB", number & 0xFFFF, 0, len(pdu) + 1, unit) + pdu


def _bits(entries):
    out = bytearray((len(entries) + 7) // 8)
    for k, v in enumerate(entries):
        out[k // 8] |= bool(v) << k % 8
    return bytes(out)


def read_order(function, count, first=0):
    return struct.pack(">BHH", function, first, count)


def write_order(function, entries, first=0):
    data = _bits(entries) if function == WRITE_COILS else struct.pack(f">{len(entries)}H", *entries)
    return struct.pack(">BHHB", function, first, len(entries), len(data)) + data


def entries_of(pdu, count):
    """What a telegram with data carries: an answer to reading, or an order to write"""
    data = pdu[6:] if pdu[0] in (WRITE_COILS, WRITE_HOLDING) else pdu[2:]
    if TABLE_OF[pdu[0]] in ("coils", "inputs"):
        return [data[k // 8] >> k % 8 & 1 for k in range(count)]
    return list(struct.unpack_from(f">{count}H", data))


# ── a server ─────────────────────────────────────────────────────────────────
class Memory:
    """The four tables of a server. It works only on bytes, like a real device."""

    def __init__(self, **sizes):
        self.tables = {name: [0] * sizes.get(name, 0) for name in TABLES}

    def answer(self, pdu):
        f = pdu[0]
        refuse = lambda error: bytes([f | 0x80, error])      # noqa: E731
        if f not in FUNCTIONS:
            return refuse(1)
        table = self.tables[TABLE_OF[f]]
        if len(pdu) < 5:
            return refuse(3)
        first, n = struct.unpack_from(">HH", pdu, 1)
        if f in MAX_READ:
            if not 1 <= n <= MAX_READ[f]:
                return refuse(3)
            if first + n > len(table):
                return refuse(2)
            entries = table[first:first + n]
            data = _bits(entries) if f in (READ_COILS, READ_INPUTS) else struct.pack(f">{n}H", *entries)
            return bytes([f, len(data)]) + data
        if f in MAX_WRITE:
            size = (n + 7) // 8 if f == WRITE_COILS else 2 * n
            if not 1 <= n <= MAX_WRITE[f] or len(pdu) != 6 + size or pdu[5] != size:
                return refuse(3)
            if first + n > len(table):
                return refuse(2)
            table[first:first + n] = entries_of(pdu, n)
            return pdu[:5]
        if f == WRITE_COIL and n not in (0, 0xFF00):
            return refuse(3)
        if first >= len(table):
            return refuse(2)
        table[first] = int(n > 0) if f == WRITE_COIL else n
        return pdu[:5]


# ── explaining ───────────────────────────────────────────────────────────────
def flag_text(flags):
    return ", ".join(name for bit, name in FLAGS.items() if flags & bit) or "none"


def _range(table, first, n):
    name = TABLES[table][0]
    return f"{name} {first}" if n == 1 else f"{name}s {first} to {first + n - 1}"


def say(frame):
    """-> (protocol, one line for the list of telegrams)"""
    s = parse(frame)
    if s is None:
        target, ip = ip_text(frame[38:42]), ip_text(frame[28:32])
        return "ARP", f"Who has {target}? Tell {ip}" if frame[21] == 1 else f"{ip} is at {mac_text(frame[22:28])}"
    if not s.payload:
        return "TCP", f"{s.source} → {s.target}  {flag_text(s.flags)}"
    pdu, asks = s.payload[7:], s.target == PORT
    f = pdu[0] & 0x7F
    what = FUNCTIONS.get(f, f"function {f}")
    if pdu[0] & 0x80:
        return "Modbus", f"Refused, {what}: {ERRORS.get(pdu[1], 'unknown error')}"
    if asks or f in (WRITE_COILS, WRITE_HOLDING):
        first, n = struct.unpack_from(">HH", pdu, 1)
        text = f"{what.split()[0]} {_range(TABLE_OF[f], first, n if f in MAX_READ or f in MAX_WRITE else 1)}"
        return "Modbus", text[0].upper() + text[1:] if asks else f"Done: {text}"
    return "Modbus", f"Answer: {what}"


def explain(frame, table=None, fmt=lambda v, ts: str(v)):
    """-> fields. table: the Table whose signals the telegram carries"""
    r = Reader(frame)
    try:
        with r.group("Ethernet", "The outer envelope of every telegram: who gets it, who sent it, and what is inside.") as g:
            dst = r.bytes("Destination", 6, mac_text, "Hardware address (MAC) of the receiver. ff:ff:ff:ff:ff:ff reaches everybody.")
            src = r.bytes("Source", 6, mac_text, "Hardware address of the sender. 02:… is an address given by software: these stations are simulated.")
            kind = r.field("Type", 2, "What follows.", {IP4: "IPv4", ARP: "ARP"})
            g["v"] = f"{mac_text(src)} → {mac_text(dst)}"
        if kind == ARP:
            arp_fields(r)
        elif kind == IP4:
            _ip(r, table, fmt)
    except (ValueError, IndexError, KeyError, struct.error) as e:
        r.open = [r.top]
        at, r.p = r.p, len(frame)
        r.note("Broken telegram", str(e), "The bytes do not fit the protocol.", at)
    layers = [f for f in r.top if f["sub"]]
    for f in layers[:3 if len(layers) > 3 else 2 if len(layers) == 3 else 0]:
        f["fold"] = True                             # the viewer shows the outer envelopes closed
    if r.p < len(frame):
        at, r.p = r.p, len(frame)
        r.note("Padding", f"{r.p - at} bytes", "Ethernet telegrams have at least 64 bytes, with the checksum at the end. Zeros fill the rest.", at)
    return r.top


def _ip(r, table, fmt):
    with r.group("IPv4", "Internet protocol: finds the way to the right device, even through routers.") as g:
        r.field("Version and length", 1, "", lambda v: f"IPv{v >> 4}, header of {(v & 15) * 4} bytes")
        r.field("Service", 1)
        length = r.field("Length", 2, "Bytes from here to the end, without Ethernet and padding.")
        r.field("Number", 2, "Counts the packets of the sender.")
        r.field("Fragment", 2, "Routers must not divide this packet.", hexa(4))
        r.field("Time to live", 1, "Every router counts it down. At 0 the packet is thrown away.")
        r.field("Protocol", 1, "", {6: "TCP"})
        r.field("Checksum", 2, "Protects this header.", hexa(4))
        a, b = r.bytes("Source", 4, ip_text), r.bytes("Destination", 4, ip_text)
        g["v"] = f"{ip_text(a)} → {ip_text(b)}, {length} bytes"
    end = 14 + length
    with r.group("TCP", "Makes a safe connection: every byte is counted and confirmed. What gets lost is sent again.") as g:
        source = r.field("Source port", 2, "Which program sends. The client takes any free number.")
        target = r.field("Destination port", 2, "Which program receives. 502 belongs to Modbus.")
        seq = r.field("Sequence", 4, "Number of the first byte in this telegram. It starts anywhere, not at 0.")
        ack = r.field("Acknowledgement", 4, "All bytes before this number have arrived.")
        size = r.field("Header length", 1, "", lambda v: f"{(v >> 4) * 4} bytes")
        flags = r.field("Flags", 1, "SYN opens, FIN closes, RST breaks off, ACK confirms, PSH: pass the data on at once.", flag_text)
        r.field("Window", 2, "So many bytes the sender of this telegram can still take.")
        r.field("Checksum", 2, "Protects header and data.", hexa(4))
        r.field("Urgent", 2, "Not used.")
        if size >> 4 > 5:
            r.bytes("Options", (size >> 4) * 4 - 20, bytes.hex, f"The largest piece that fits into one telegram: {MSS} bytes.")
        g["v"] = f"{source} → {target}, {flag_text(flags)}, {end - r.p} bytes of data"
        del seq, ack
    if r.p < end:
        _modbus(r, end, target == PORT, table, fmt)


def _modbus(r, end, asks, table, fmt):
    with r.group("Modbus TCP", "Seven bytes in front of every order and every answer.") as g:
        number = r.field("Transaction", 2, "The answer repeats this number, so the client knows to which order it belongs.")
        r.field("Protocol", 2, "0 means Modbus.")
        r.field("Length", 2, "Bytes that follow.")
        r.field("Unit", 1, "For devices behind a converter to a serial line. A device with its own IP address ignores it.")
        g["v"] = f"transaction {number}"
    with r.group("Modbus", "The order itself. It has been the same since 1979, on serial lines as well.") as g:
        code = r.field("Function", 1, "What to do. In an answer, bit 7 means: refused.",
                       lambda v: f"{v & 0x7F}, {FUNCTIONS.get(v & 0x7F, 'unknown')}" + (", refused" if v & 0x80 else ""))
        f, start = code & 0x7F, TABLES[TABLE_OF[code & 0x7F]][1] if code & 0x7F in TABLE_OF else 0
        g["v"] = FUNCTIONS.get(f, "unknown")
        if code & 0x80:
            r.field("Reason", 1, "Why the server refuses.", ERRORS)
            return
        n, zero = None, f"Counting starts at 0 here. Many manuals call the same place {start:05d}. This is the most common mistake with Modbus."
        if f in (WRITE_COIL, WRITE_REGISTER):
            r.field("Address", 2, zero)
            r.field("Value", 2, "The answer repeats the order.", {0xFF00: "on", 0: "off"} if f == WRITE_COIL else None)
            return
        if asks or f in MAX_WRITE:
            r.field("First address", 2, zero)
            n = r.field("Quantity", 2, f"How many {TABLES[TABLE_OF[f]][0]}s.")
        if r.p < end:
            r.field("Bytes", 1, "Length of the data.")
            base = r.p
            if table is not None and table.name == TABLE_OF[f] and (n is None or n == table.size):
                pdu = r.data[base - (6 if asks else 2):end]
                values = table.unpack(entries_of(pdu, table.size))
                for (name, goal, ts), (at, count), v in zip(table.signals, table.places, values):
                    kind = ts.split(":")[-1]
                    if table.bits:
                        r.note(name, fmt(v, ts), f"{kind}, {TABLES[table.name][0]} {at}: bit {at % 8} of this byte. The receiver writes it to {goal}.", base + at // 8, base + at // 8 + 1)
                    else:
                        r.note(name, fmt(v, ts), f"{kind}, {_range(table.name, at, count)}, highest byte first. The receiver writes it to {goal}."
                               + (" Modbus only knows registers of 16 bits. Which half comes first is up to the manufacturer; here the higher one." if count > 1 else ""),
                               base + 2 * at, base + 2 * (at + count))
                r.p = end
            else:
                r.bytes("Data", end - r.p, bytes.hex)

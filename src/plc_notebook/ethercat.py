"""EtherCAT telegrams, byte for byte: building them, letting slaves work on them, and explaining them.

The slaves here do what an EtherCAT slave controller (ESC) does: they change the telegram while it passes through. They
know only their registers and the bytes of the telegram, so a wrong telegram does not work here either.
Unlike PROFINET, EtherCAT sends the lowest byte of a number first.
"""
import struct
from collections import namedtuple

from .wire import Reader, hexa, mac_text, signal_fields

ETHERCAT = 0x88A4
BROADCAST = b"\xff" * 6
VENDOR, PRODUCT = 0xFFFFFFFF, 0x00000001             # nobody's number: these slaves are simulated
MAX_PAYLOAD = 1498                                   # bytes of datagrams in one telegram
LOGICAL, STRIDE = 0x00010000, 0x00001000             # the slaves lie one behind the other in the process image
OUT_RAM = 0x1100                                     # where the outputs start in the memory of a slave
INIT, PREOP, SAFEOP, OP, FAULT = 1, 2, 4, 8, 0x10
AL_NAMES = {INIT: "INIT", PREOP: "PREOP", SAFEOP: "SAFEOP", OP: "OP"}
ADDRESS, AL_CONTROL, AL_STATUS, DOG_TIME, EEPROM, FMMU, SYNC = 0x0010, 0x0120, 0x0130, 0x0420, 0x0502, 0x0600, 0x0800
BAD_CHANGE, NO_OUTPUTS, NO_INPUTS, DOG_EXPIRED = 0x0011, 0x001D, 0x001E, 0x001B
APRD, APWR, FPRD, FPWR, BRD, LRW = 1, 2, 4, 5, 7, 12
# number: (name, kind of address, reads, writes)
COMMANDS = {1: ("APRD", "position", 1, 0), 2: ("APWR", "position", 0, 1), 4: ("FPRD", "address", 1, 0), 5: ("FPWR", "address", 0, 1),
            7: ("BRD", "all", 1, 0), 8: ("BWR", "all", 0, 1), 10: ("LRD", "logical", 1, 0), 11: ("LWR", "logical", 0, 1), 12: ("LRW", "logical", 1, 1)}
Datagram = namedtuple("Datagram", "cmd index address data wkc at")


# ── building ─────────────────────────────────────────────────────────────────
def at_position(position, register):
    """The slave at this place in the line, counted from 0. Every slave adds 1; the one that finds 0 is meant."""
    return struct.pack("<HH", -position & 0xFFFF, register)


def at_address(address, register):
    return struct.pack("<HH", address, register)


def build(src, datagrams, index):
    """datagrams: [(command, 4 bytes of address, data)]"""
    out = b""
    for k, (cmd, address, data) in enumerate(datagrams):
        more = 0x8000 if k < len(datagrams) - 1 else 0
        out += struct.pack("<BB4sHH", cmd, index + k & 0xFF, address, len(data) | more, 0) + data + bytes(2)
    frame = BROADCAST + src + struct.pack(">H", ETHERCAT) + struct.pack("<H", len(out) | 0x1000) + out
    return frame + bytes(max(0, 60 - len(frame)))


def parse(frame):
    found, p, more = [], 16, True
    while more:
        cmd, index, address, size, _ = struct.unpack_from("<BB4sHH", frame, p)
        more, n = size & 0x8000, size & 0x7FF
        found.append(Datagram(cmd, index, address, bytes(frame[p + 10:p + 10 + n]), int.from_bytes(frame[p + 10 + n:p + 12 + n], "little"), p + 10))
        p += 12 + n
    return found


def sync_managers(out_size, in_size):
    """Watch over the memory for the outputs and inputs. Three buffers each: writing and reading never disturb each other."""
    return struct.pack("<HHBBBB", OUT_RAM, out_size, 0x64, 0, 1, 0) + struct.pack("<HHBBBB", in_ram(out_size), in_size, 0x20, 0, 1, 0)


def in_ram(out_size):
    return OUT_RAM + -(-3 * out_size // 0x100) * 0x100


def memory_units(logical, out_size, in_size):
    """FMMUs: translate between the common process image and the memory of this slave."""
    def one(start, size, ram, way):
        return struct.pack("<IHBBHBBB3x", start, size, 0, 7, ram, 0, way, 1)
    return one(logical, out_size, OUT_RAM, 2) + one(logical + out_size, in_size, in_ram(out_size), 1)


class Side:
    """The bytes of one direction: a status byte, then the signals.

    EtherCAT itself does not say whether the PLC of the sender is in RUN. As usual with couplers between two PLCs, a status
    byte in the process data does.
    """

    def __init__(self, area):
        self.area, self.size = area, 1 + area.size

    def pack(self, values, running):
        return bytes([running]) + self.area.pack(values if running else self.area.zeros())

    def unpack(self, data):
        """-> (values, is the sender in RUN)"""
        return (self.area.unpack(data[1:]), True) if data[0] & 1 else (self.area.zeros(), False)


# ── a slave ──────────────────────────────────────────────────────────────────
class SlaveController:
    """The registers and the memory of one slave, and what it does with a telegram."""

    def __init__(self):
        self.reset()

    def reset(self):
        """Power on"""
        self.ram = bytearray(0x3000)
        self.ram[AL_STATUS] = INIT
        self.set(DOG_TIME, 2, 1000)                  # x 0.1 ms
        self.heard = 0.0                             # when outputs last arrived
        self.units = []                              # the FMMUs that are switched on: (logical address, bytes, place in the memory, way)

    def number(self, at, n):
        return int.from_bytes(self.ram[at:at + n], "little")

    def set(self, at, n, value):
        self.ram[at:at + n] = value.to_bytes(n, "little")

    @property
    def state(self):
        return self.ram[AL_STATUS]

    def fail(self, code, state):
        self.ram[AL_STATUS] = state | FAULT
        self.set(AL_STATUS + 4, 2, code)

    def check_watchdog(self, now):
        """-> True if it expires now"""
        if self.state != OP or now - self.heard < self.number(DOG_TIME, 2) / 10:
            return False
        self.fail(DOG_EXPIRED, SAFEOP)
        return True

    def process(self, frame, now, datagrams=None):
        """Changes the telegram, as it passes. datagrams: where they stand, if known. -> True if new outputs have arrived"""
        outputs = False
        for d in datagrams or parse(frame):
            _, kind, reads, writes = COMMANDS[d.cmd]
            n, end = len(d.data), d.at + len(d.data)
            if kind == "logical":
                read, wrote = self._logical(frame, d, reads, writes)
                outputs |= wrote
                done = read + (2 if reads else 1) * wrote
            else:
                station, register = struct.unpack_from("<HH", frame, d.at - 8)      # slaves before have counted
                mine = kind == "all" or station == (0 if kind == "position" else self.number(ADDRESS, 2))
                if kind != "address":
                    struct.pack_into("<H", frame, d.at - 8, station + 1 & 0xFFFF)
                done = 0
                if mine and register + n <= len(self.ram):
                    if reads:
                        for k in range(n):           # broadcast: the bits of all slaves come together
                            frame[d.at + k] = self.ram[register + k] | (frame[d.at + k] if kind == "all" else 0)
                    if writes:
                        self._write(register, d.data, now)
                    done = 1
            if done:
                struct.pack_into("<H", frame, end, int.from_bytes(frame[end:end + 2], "little") + done)
        if outputs:
            self.heard = now
        return outputs

    def _logical(self, frame, d, reads, writes):
        start, hits = int.from_bytes(d.address, "little"), [False, False]
        for logical, n, ram, way in self.units:
            if logical < start or logical + n > start + len(d.data):
                continue
            at = d.at + logical - start
            if way == 1 and reads:
                frame[at:at + n] = self.ram[ram:ram + n]
                hits[0] = True
            elif way == 2 and writes:
                self.ram[ram:ram + n] = frame[d.at + logical - start:d.at + logical - start + n]
                hits[1] = True
        return hits

    def _write(self, register, data, now):
        if register == AL_CONTROL:
            self.set(AL_CONTROL, 2, data[0])
            self._change(data[0] & 15, data[0] & FAULT, now)
        elif register == EEPROM:
            self.ram[register:register + len(data)] = data
            if data[1] == 1 and data[2] == 8:        # read from word 8 on: vendor and product
                self.ram[EEPROM + 6:EEPROM + 14] = struct.pack("<II", VENDOR, PRODUCT)
        else:
            self.ram[register:register + len(data)] = data
            if FMMU <= register < SYNC:
                units = [struct.unpack_from("<IHBBHBBB", self.ram, FMMU + 16 * k) for k in range(8)]
                self.units = [(logical, n, ram, way) for logical, n, _, _, ram, _, way, active in units if active]

    def _change(self, wanted, acknowledged, now):
        old = self.state
        if old & FAULT:
            if not acknowledged:
                return
            self.set(AL_STATUS + 4, 2, 0)
        old &= 15
        if wanted not in AL_NAMES or wanted > 2 * old:             # up only one step at a time
            return self.fail(BAD_CHANGE, old)
        if wanted == SAFEOP and old == PREOP:                      # are there sync managers that are switched on?
            for k, code in ((0, NO_OUTPUTS), (1, NO_INPUTS)):
                if not self.number(SYNC + 8 * k + 2, 2) or not self.ram[SYNC + 8 * k + 6]:
                    return self.fail(code, old)
        self.ram[AL_STATUS] = wanted
        self.heard = now


# ── explaining ───────────────────────────────────────────────────────────────
Block = namedtuple("Block", "name out into")         # in the process image, by its logical address. out, into: Side
REGISTERS = {ADDRESS: "station address", AL_CONTROL: "state request", AL_STATUS: "state", DOG_TIME: "watchdog time", EEPROM: "EEPROM",
             FMMU: "address translation (FMMU)", SYNC: "sync managers"}
_CODES = {0: "no error", BAD_CHANGE: "this change of state is not allowed", DOG_EXPIRED: "watchdog expired: no outputs arrived in time",
          NO_OUTPUTS: "sync manager for outputs is wrong", NO_INPUTS: "sync manager for inputs is wrong"}
_ADDRESSING = {"position": "By place in the line: every slave adds 1 to the address. The one that finds 0 is meant.",
               "address": "By the station address that the master has given to the slave.", "all": "All slaves carry it out.",
               "logical": "By an address in the common process image. Every slave knows its part of it."}


def state_text(v):
    names = [name for bit, name in AL_NAMES.items() if v & bit]
    return (" and ".join(names) or "none") + (", with error" if v & FAULT else "")


def explain(frame, image=None, back=False, fmt=lambda v, ts: str(v)):
    """-> (fields, protocol, info). image: {logical address: Block}. back: after passing the slaves. fmt: function(value, type)"""
    r = Reader(frame)
    infos = []
    try:
        with r.group("Ethernet", "The outer envelope. EtherCAT uses normal Ethernet telegrams, but no IP addresses.") as g:
            r.bytes("Destination", 6, mac_text, "ff:ff:ff:ff:ff:ff. The address does not matter: the telegram passes through every slave anyway.")
            src = r.bytes("Source", 6, mac_text, "Hardware address of the master. The first slave sets bit 1 of the first byte to mark the telegram as "
                          "processed. Here it is always set: 02:… is an address given by software.")
            r.field("Type", 2, "0x88a4 is EtherCAT.", {ETHERCAT: "EtherCAT"})
            g["v"] = f"{mac_text(src)}, {'back at the master' if back else 'from the master'}"
        r.order = "little"
        with r.group("EtherCAT", "One telegram carries several datagrams, one behind the other. Each is an order to one or all slaves.") as g:
            head = r.field("Length and type", 2, "Bytes of all datagrams together, and type 1: commands. EtherCAT sends the lowest byte first.",
                           lambda v: f"{v & 0x7FF} bytes, type {v >> 12}")
            g["v"] = f"{head & 0x7FF} bytes"
        end, k = r.p + (head & 0x7FF), 0
        while r.p < end:
            k += 1
            infos.append(_datagram(r, k, image or {}, back, fmt))
    except (ValueError, IndexError, KeyError, struct.error) as e:
        infos.append(f"broken telegram: {e}")
    if r.p < len(frame):
        rest = len(frame) - r.p
        r.p = len(frame)
        r.note("Padding", f"{rest} bytes", "Ethernet telegrams have at least 64 bytes, with the checksum at the end. Zeros fill the rest.", len(frame) - rest)
    return r.top, "ECAT", ", ".join(infos)


def _datagram(r, number, image, back, fmt):
    with r.group(f"Datagram {number}") as g:
        cmd = r.field("Command", 1, "The letters say how the slave is addressed and what happens: RD read, WR write, RW both.",
                      lambda v: f"{COMMANDS[v][0] if v in COMMANDS else 'unknown'} ({v})")
        name, kind, reads, writes = COMMANDS[cmd]
        r.field("Index", 1, "The master recognizes by it which answer belongs to which order.")
        if kind == "logical":
            address = r.field("Logical address", 4, _ADDRESSING[kind], hexa(8))
            block = image.get(address)
            what = block.name if block else hexa(8)(address)
        else:
            station = r.field({"position": "Position", "address": "Station address", "all": "Counter"}[kind], 2, _ADDRESSING[kind],
                              (lambda v: f"0x{v:04x}, {'counted up by the slaves' if back else f'slave {(-v & 0xFFFF) + 1} in the line'}") if kind == "position"
                              else (lambda v: f"{v}" + (", counted up by the slaves" if back else "")) if kind == "all" else None)
            register = r.field("Register", 2, "Which memory place of the slave.", lambda v: f"0x{v:04x}, {REGISTERS.get(v, 'memory')}")
            who = {"position": "by position", "address": str(station), "all": "all slaves"}[kind]
            what = f"{who}, {REGISTERS.get(register, hexa(4)(register))}"
        size = r.field("Length and flags", 2, "Bytes of data. The highest bit says whether another datagram follows.",
                       lambda v: f"{v & 0x7FF} bytes, {'another one follows' if v & 0x8000 else 'the last one'}")
        r.field("Interrupt", 2, "Slaves can report events here. Not used.", hexa(4))
        n = size & 0x7FF
        value = ""
        with r.group("Data") as data:
            if kind == "logical" and block:
                value = _process_data(r, block, back, fmt)
            elif kind == "logical":
                r.bytes("Bytes", n, bytes.hex)
            elif reads and not writes and not back:
                r.bytes("Empty", n, lambda b: f"{len(b)} bytes", "Room for the answer. The slave fills it in while the telegram passes through.")
            else:
                value = _register(r, register, n, reads)
            data["v"] = value
        wkc = r.field("Working counter", 2, "Every slave that has carried out the order adds to it: 1 for reading, 2 for writing within LRW, otherwise 1. "
                      "The master compares it with what it expects.", lambda v: f"{v}" + ("" if back else ", nobody has worked on it yet"))
        g["v"] = f"{name}, {what}"
        text = f"{name} {what}" + (f": {value}" if value and kind != "logical" else "")
        return text + (f", WKC {wkc}" if back else "")


def _process_data(r, block, back, fmt):
    for side, name, why in ((block.out, "Outputs", f"From the master to {block.name}. The slave takes them out as the telegram passes."),
                            (block.into, "Inputs", f"From {block.name} to the master. " + (
                                "The slave has put them in while the telegram passed." if back else "Still empty: the slave puts them in while the telegram passes."))):
        with r.group(name, why) as g:
            base = r.p
            if side is block.into and not back:
                r.bytes("Empty", side.size, lambda b: f"{len(b)} bytes", why)
                continue
            r.field("Status", 1, "Bit 0: the PLC of the sender is in RUN. Without it, the receiver uses 0. This byte belongs to the "
                    "process data; EtherCAT itself does not define it.", {0: "PLC in STOP", 1: "PLC in RUN"})
            values = side.area.unpack(r.data[base + 1:base + side.size])
            signal_fields(r, side.area, base + 1, [fmt(v, ts) for v, (_, _, ts) in zip(values, side.area.signals)])
            r.p = base + side.size
            g["v"] = f"{len(values)} signal{'s' if len(values) != 1 else ''}"
    return ""


def _register(r, register, n, reads):
    """-> short text for the list"""
    end = r.p + n
    text = ""
    if register == ADDRESS and n == 2:
        text = str(r.field("New address", 2, "From now on the slave can be reached by this number, wherever it stands in the line."))
    elif register == AL_CONTROL and n == 2:
        v = r.field("Wanted state", 2, "INIT, PREOP, SAFEOP, OP: one step after the other. Bit 4 acknowledges an error.",
                    lambda v: state_text(v & 15) + (", acknowledge error" if v & FAULT else ""))
        text = state_text(v & 15) + (", acknowledge error" if v & FAULT else "")
    elif register == AL_STATUS:
        text = state_text(r.field("State", 2, "INIT: only just switched on. PREOP: can be set up. SAFEOP: inputs work, outputs stay at 0. OP: everything works. "
                                  "Bit 4: error. If all slaves are asked at once, their bits come together.", state_text))
        if n == 6:
            r.field("Reserved", 2)
            code = r.field("Error code", 2, "Why the slave has left the wanted state.", lambda v: f"0x{v:04x}, {_CODES.get(v, 'unknown')}")
            text += f", {_CODES.get(code, hexa(4)(code))}" if code else ""
    elif register == DOG_TIME and n == 2:
        text = f"{r.field('Watchdog time', 2, 'In units of 0.1 ms. Without new outputs for this long, the slave switches its outputs to 0.', lambda v: f'{v} = {v / 10:g} ms') / 10:g} ms"
    elif register == EEPROM:
        order = r.field("Order and status", 2, "0x0100: read. A slave keeps in its EEPROM who it is.", hexa(4))
        word = r.field("Address in the EEPROM", 4, "Counted in words of 2 bytes. From word 8 on: vendor and product.")
        text = f"read from word {word}" if order else ""
        if n == 14:
            vendor = r.field("Vendor ID", 4, "Every manufacturer has its number. 0xffffffff belongs to nobody: this slave is simulated.", hexa(8))
            product = r.field("Product code", 4, "", hexa(8))
            text = f"vendor 0x{vendor:08x}, product 0x{product:08x}"
    elif register == SYNC and n % 8 == 0:
        for k in range(n // 8):
            with r.group(f"Sync manager {k}", "Guards a part of the memory: who may write, who may read, and that nobody sees half-written data.") as g:
                start = r.field("Start in the memory", 2, "", hexa(4))
                size = r.field("Length", 2, "Status byte and signals.", lambda v: f"{v} bytes")
                way = r.field("Control", 1, "0x64: the master writes, with watchdog. 0x20: the master reads. Both with three buffers.",
                              lambda v: f"0x{v:02x}, {'outputs' if v & 4 else 'inputs'}" + (", with watchdog" if v & 0x40 else ""))
                r.field("Status", 1)
                r.field("Active", 1, "", {0: "off", 1: "on"})
                r.field("Control by the slave", 1)
                g["v"] = f"{'outputs' if way & 4 else 'inputs'}, {size} bytes at 0x{start:04x}"
    elif register == FMMU and n % 16 == 0:
        for k in range(n // 16):
            with r.group(f"FMMU {k}", "Says which part of the common process image belongs to which memory of this slave.") as g:
                start = r.field("Logical address", 4, "Where it starts in the process image.", hexa(8))
                size = r.field("Length", 2, "", lambda v: f"{v} bytes")
                r.field("First bit", 1)
                r.field("Last bit", 1, "0 to 7: whole bytes.")
                ram = r.field("Start in the memory", 2, "", hexa(4))
                r.field("First bit in the memory", 1)
                way = r.field("Direction", 1, "Seen from the master.", {1: "read", 2: "write"})
                r.field("Active", 1, "", {0: "off", 1: "on"})
                r.field("Reserved", 3)
                g["v"] = f"{'outputs' if way == 2 else 'inputs'}, {size} bytes, 0x{start:08x} ↔ 0x{ram:04x}"
    if r.p < end:
        r.bytes("Bytes", end - r.p, bytes.hex)
    return text

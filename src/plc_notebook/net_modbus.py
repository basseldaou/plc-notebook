"""A simulated Modbus TCP network: a client that asks its servers one after the other, each through its own connection."""
from types import SimpleNamespace

from . import modbus as mb
from .network import Device, Network, NetworkError, Station
from .wire import arp, ip_text

ABOUT = {
    "arp": "Before the first IP telegram, the client asks which hardware address belongs to this IP address. Without an answer it asks again every second.",
    "arp_reply": "The device answers with its hardware address.",
    "syn": "The client wants to open a connection to port 502. SYN carries the number from which it counts its bytes.",
    "syn_ack": "The server agrees and names its own number.",
    "ack": "The client confirms. The connection is open, and both sides can send. This is called the three-way handshake.",
    "write_coils": "The client writes the BOOL signals into the coils of the server.",
    "write_holding": "The client writes the numbers into the holding registers of the server.",
    "read_inputs": "The client asks for the BOOL signals of the server. In Modbus a server never sends anything by itself.",
    "read_registers": "The client asks for the numbers of the server.",
    "written": "The server confirms what it has written. At the same time, TCP confirms that the order has arrived.",
    "answer": "The server sends the values that the client has asked for.",
    "refused": "The server has understood the order, but cannot carry it out. Here its PLC is not in RUN. The client sets the received values to 0 and asks again in the next cycle.",
    "taken": "The client confirms the last answer of this cycle. TCP confirms everything that arrives; with an order following at once, it does so inside that order.",
    "again": "No confirmation has come, so TCP sends the same bytes once more, waiting twice as long each time. The program does not notice this.",
    "lost": "There was no answer for the whole TIMEOUT. The client gives up the connection, sets the received values to 0, and tries to connect again.",
    "unknown": "The device was switched off in between and knows nothing about this connection. It breaks it off, and the client opens a new one.",
    "fin": "The client closes the connection properly, because the signals have changed.",
    "fin_ack": "The server agrees and closes its side, too.",
    "bye": "The client confirms the end.",
}
STEPS = ("arp", "arp_reply", "syn", "syn_ack", "ack")
TRAVEL, WORK = 0.2, 0.6                              # ms, assumed: through the switch; the server prepares its answer
REPEAT = 200                                         # ms until TCP sends something again for the first time
UNIT, TICK = 1, 10


class Lost(Exception):
    """The connection is gone."""


def _address(station, number):
    station.mac, station.ip = bytes([2, 0, 0, 0, 0, number]), bytes([192, 168, 0, number])
    station.where = ip_text(station.ip)


class Server(Device):
    def __init__(self, network, spec, number):
        super().__init__(network, spec, number)
        _address(self, 10 + number)
        self.where += f", port {mb.PORT}"
        self.detail = f"timeout {self.watchdog} ms"
        # the server itself
        self.memory, self.open, self.heard = None, None, None         # open: port of the client; heard: when the last order came
        # the client's side of the connection
        self.port, self.mine, self.theirs, self.orders = 0, 0, 0, 0   # next numbers of the bytes from client and server

    def lay_out(self, out, into):
        self.out = [mb.Table(name, out.signals) for name in ("coils", "holding")]
        self.into = [mb.Table(name, into.signals) for name in ("inputs", "registers")]
        for table, most in zip((*self.out, *self.into), (1968, 123, 2000, 125)):
            if table.size > most:
                self.out = None
                raise NetworkError([f"line {self.spec['line']}: {self.name} needs {table.size} {mb.TABLES[table.name][0]}s. One telegram holds {most}"])
        self.memory = mb.Memory(**{t.name: t.size for t in (*self.out, *self.into)})

    def place(self, is_out, k):
        return next(p for p in (t.place(k) for t in (self.out if is_out else self.into)) if p)

    @property
    def fits(self):
        return self.out is not None and self.present() == self.programs

    def silence(self):
        self.quiet(True)
        self.quiet(False)

    @staticmethod
    def merge(tables, entries):
        """Values of all signals, in the order of the signals"""
        found = {k: v for t, e in zip(tables, entries) for k, v in zip(t.order, t.unpack(e))}
        return [found[k] for k in sorted(found)]

    def work(self, pdu, now):
        """The server carries out an order. -> answer"""
        if not self.runs or not self.fits:
            return bytes([pdu[0] | 0x80, 4])
        fresh, self.heard = self.heard is None, now
        tables = self.memory.tables
        values = self.take(self, self.spec["into"])
        for t in self.into:
            tables[t.name][:] = t.pack(values)
        answer = self.memory.answer(pdu)
        if fresh or pdu[0] in mb.MAX_WRITE:
            self.give(self, self.merge(self.out, [tables[t.name] for t in self.out]), self.spec["alive"], True)
        return answer


class ModbusNetwork(Network):
    title, roles, find, shape = "Modbus TCP", ("Client", "Server"), "registers", "star"
    max_bytes = 250

    def __init__(self, *args):
        self.session = 0
        super().__init__(*args)
        task = lambda d: SimpleNamespace(due=0.0, server=d, life=self.run_server(d))      # noqa: E731
        self.tasks += [task(d) for d in self.devices]

    def make_stations(self):
        self.controller = Station(self, self.spec["controller"])
        _address(self.controller, 1)
        self.period = self.spec["cycle"]
        self.controller.where += f", cycle {self.period} ms"
        self.devices = [Server(self, d, i) for i, d in enumerate(self.spec["devices"])]

    def restart(self, task, text):
        if isinstance(task, Server):
            super().restart(task, text)
        else:
            task.life = self.run_server(task.server)

    def run_server(self, d):
        """What the server does without being asked: it notices that no orders come any more."""
        while True:
            if d.plc is None:
                d.open = d.heard = None              # switched off: everything is forgotten
            elif d.heard is not None and self.t - d.heard > d.watchdog:
                d.heard = None
                d.quiet(False)
                if d.memory:
                    d.memory.tables["coils"][:] = [0] * len(d.memory.tables["coils"])
                    d.memory.tables["holding"][:] = [0] * len(d.memory.tables["holding"])
            yield TICK

    # -- telegrams -----------------------------------------------------------------------
    def send(self, d, there, key, flags=mb.ACK, payload=b"", kind="setup", table=None):
        """there: from the client to the server"""
        c = self.controller
        a, b, ports = (c, d, (d.port, mb.PORT)) if there else (d, c, (mb.PORT, d.port))
        seq, ack = (d.mine, d.theirs) if there else (d.theirs, d.mine)
        frame = mb.tcp(a, b, *ports, seq, ack if flags & mb.ACK else 0, flags, payload, self.count)
        n = len(payload) + bool(flags & (mb.SYN | mb.FIN))            # these two count like one byte
        if there:
            d.mine = d.mine + n & 0xFFFFFFFF
        else:
            d.theirs = d.theirs + n & 0xFFFFFFFF
        again = kind == "cyclic" or key == "refused"                  # these come in every cycle; compared is what has the same function
        self.record(frame, key, a.name, b.name, kind, table, (d.last.setdefault(payload[7:8], {}), payload[7:]) if again else None)

    def _order(self, d, key, pdu, table):
        """One order and its answer. table: whose signals travel. -> answer"""
        d.orders += 1
        order = mb.wrap(d.orders, UNIT, pdu)
        writes, start, pause = key.startswith("write"), self.t, REPEAT
        first, end, sent = d.mine, start + d.watchdog, start
        self.send(d, True, key, mb.PSH | mb.ACK, order, "cyclic", table if writes else None)
        while True:
            yield TRAVEL
            if d.reachable:
                break
            yield max(0.01, min(sent + pause, end) - self.t)
            if self.controller.plc is None:
                raise Lost
            if self.t >= end - 0.01:
                self.send(d, True, "lost", mb.RST | mb.ACK, kind="alarm")
                raise Lost
            pause, sent = 2 * pause, self.t
            d.mine = first
            self.send(d, True, "again", mb.PSH | mb.ACK, order, "alarm")
        if d.open != d.port:
            self.send(d, False, "unknown", mb.RST, kind="alarm")
            raise Lost
        answer = d.work(pdu, self.t)
        yield WORK
        if not d.reachable:                          # the cable was cut in this very moment; the next order will notice it
            raise Lost
        good = not answer[0] & 0x80
        self.send(d, False, ("written" if writes else "answer") if good else "refused", mb.PSH | mb.ACK, mb.wrap(d.orders, UNIT, answer), "cyclic" if good else "alarm",
                  table if good and not writes else None)
        yield TRAVEL
        return answer

    # -- the client ------------------------------------------------------------------------
    def live(self, d):
        c = self.controller
        while True:
            if d.online:
                d.quiet(True)
            d.last.clear()
            if c.plc is None:
                d.state, d.text = "wait", f"PLC {c.name} is not there yet"
                yield 200
                continue
            try:
                d.check()
            except NetworkError as e:
                d.state, d.text = "error", "\n".join(e.args[0])
                yield 500
                continue
            d.state = "search"
            d.text = "" if d.reachable else "The cable is unplugged" if d.plc else f"PLC {d.name} is not there yet"
            self.record(arp(d.mac, c.mac, True, c.ip, d.ip), "arp", c.name, "all", "setup")
            yield TRAVEL
            if not d.reachable:
                yield 1000 - TRAVEL
                continue
            self.record(arp(c.mac, d.mac, False, d.ip, c.ip), "arp_reply", d.name, c.name, "setup")
            d.state, d.text = "connect", ""
            yield TRAVEL
            try:
                yield from self._connect(d)
                d.state = "data"
                yield from self._poll(d)
            except Lost:
                pass
            yield 100

    def _connect(self, d):
        self.session += 1
        d.port = 49152 + self.session % 16000
        d.mine, d.theirs = (self.session * 0x1F3D5B79 + k & 0xFFFFFFFF for k in (0x2C9A0F31, 0x7E11B6D4))       # any numbers, but new ones each time
        self.send(d, True, "syn", mb.SYN)
        yield TRAVEL
        if not d.reachable:
            raise Lost
        d.open = d.port
        self.send(d, False, "syn_ack", mb.SYN | mb.ACK)
        yield TRAVEL
        self.send(d, True, "ack")
        yield TRAVEL

    def _poll(self, d):
        c, before = self.controller, [a.signals for a in d.areas]
        while c.plc is not None:
            start = self.t
            if d.present() != d.programs and d.plc is not None:       # another program was loaded
                try:
                    d.check()
                    fits = [a.signals for a in d.areas] == before
                except NetworkError:
                    fits = False
                if not fits:
                    yield from self._close(d)
                    return
            if c.runs:
                yield from self._cycle(d)
            elif d.online:
                d.quiet(True)
            yield max(0.1, self.period - (self.t - start))

    def _cycle(self, d):
        c, read = self.controller, []
        values = d.take(c, d.spec["out"])
        orders = [(f"write_{t.name}", mb.write_order(f, t.pack(values)), t) for t, f in zip(d.out, (mb.WRITE_COILS, mb.WRITE_HOLDING)) if t.size]
        orders += [(f"read_{t.name}", mb.read_order(f, t.size), t) for t, f in zip(d.into, (mb.READ_INPUTS, mb.READ_REGISTERS)) if t.size]
        good = True
        for key, pdu, table in orders:
            answer = yield from self._order(d, key, pdu, table)
            if answer[0] & 0x80:
                good = False
                break
            if key.startswith("read"):
                read.append((table, mb.entries_of(answer, table.size)))
        self.send(d, True, "taken", kind="cyclic")
        if good and c.runs and d.fits:
            d.online = True
            d.give(c, d.merge(*zip(*read)) if read else [], d.spec["online"], True)
        elif d.online:
            d.quiet(True)

    def _close(self, d):
        self.send(d, True, "fin", mb.FIN | mb.ACK)
        yield TRAVEL
        if d.reachable:
            d.open = None
            self.send(d, False, "fin_ack", mb.FIN | mb.ACK)
            yield TRAVEL
            self.send(d, True, "bye")

    # -- for the viewer ------------------------------------------------------------------------
    def explain(self, rec):
        about = ABOUT[rec.key]
        if rec.key in STEPS:
            about = f"Step {STEPS.index(rec.key) + 1} of {len(STEPS)} of the start. {about}"
        return mb.explain(rec.frame, rec.layout, self.text_of), *self.summary(rec), about

    def summary(self, rec):
        """If values have changed, the text names them."""
        protocol, info = mb.say(rec.frame)
        if rec.key == "again":
            info = "Sent again: " + info
        elif rec.key == "lost":
            info = f"No answer from {rec.b}, connection given up. {info}"
        elif rec.key == "unknown":
            info = f"{rec.a} does not know this connection. {info}"
        elif rec.layout and rec.before and rec.before[1] is not None and rec.before[1].signals == rec.layout.signals:
            table = rec.layout
            new, old = (table.unpack(mb.entries_of(mb.parse(f).payload[7:], table.size)) for f in (rec.frame, rec.before[0]))
            info = ", ".join(f"{s[0]} = {self.text_of(v, s[2])}" for s, v, o in zip(table.signals, new, old) if v != o) or info
        return protocol, info

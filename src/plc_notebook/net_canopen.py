"""A simulated CANopen network: a bus to which all nodes are connected, and on which only one can send at a time."""
import math
from types import SimpleNamespace

from . import canopen as co
from .network import Device, Network, NetworkError, Station

ABOUT = {
    "reset": "The manager wants to know who is there and orders the node to start its communication again. All settings go back to their defaults.",
    "bootup": "The node says once that it is ready to be set up. It is now PRE-OPERATIONAL: it can be set up, but does not exchange signals yet.",
    "type": "The manager reads object 1000 of the node: what kind of device is it? Every CANopen device has this object.",
    "vendor": "The manager reads who has made the node. A real manager compares this with its configuration, so that nobody can mix up two devices.",
    "watch": "The node learns to watch the heartbeat of the manager. If it is missing for too long, the node stops exchanging signals and works with 0.",
    "beat": "The node learns how often it has to send its own heartbeat. The manager watches it.",
    "pdo": "The manager lays down which signals travel in which telegram. The telegram is switched off, filled anew, and switched on again. After that, a telegram with signals needs no names or addresses inside.",
    "start": "The manager starts the node. From now on it is OPERATIONAL and exchanges signals.",
    "lost": "The heartbeat of this node was missing for too long. The manager sets the received values to 0 and tries to start the node again. The other nodes go on working.",
    "halt": "The PLC of the manager is in STOP. It takes the nodes back to PRE-OPERATIONAL: they exchange no signals any more and work with 0.",
    "sync": "The beat for all nodes. With it, every node uses the values it has received before, and sends its own values. So all values belong to the same moment.",
    "out": "Signals from the manager to a node. The node keeps them until the next SYNC and only then gives them to its program.",
    "into": "Signals from a node. All nodes want to answer the SYNC at the same moment; the lowest identifier goes first.",
    "heartbeat": "A sign of life with the state of the sender. If it is missing for twice this time, the sender counts as lost.",
    "error": "The node reports by itself that something is wrong and leaves the state OPERATIONAL. Emergency telegrams have low identifiers, so they overtake signals and settings.",
    "good": "The node reports that its error is gone. The manager can start it again.",
    "alone": "In CAN, every telegram has to be confirmed by at least one other node. If nobody is there, the CAN chip repeats it again and again. Here the message appears only once.",
}
STEPS = ("reset", "bootup", "type", "vendor", "watch", "beat", "pdo", "start")
MANAGER = 1                                          # number of the manager
RETRY, ANSWER = 500, 100                             # ms: between two attempts to find a node; waiting for the answer to an SDO
TICK = 10                                            # ms: how often a station looks at its PLC


class Lost(Exception):
    """A node does not answer."""


class Node(Device):
    def __init__(self, network, spec, number):
        super().__init__(network, spec, number)
        self.id = spec["id"]
        self.where = f"node {self.id}"
        # the node itself
        self.nmt, self.book, self.errors, self.inbox = None, co.Dictionary(self.id), [], {}      # nmt: its state, None: switched off
        self.heard = None                            # when the heartbeat of the manager came, None: not watching yet
        self.step = "type"                           # what the manager is setting up, for the explanation of the answers
        # what the manager knows about it
        self.known, self.ready, self.fault, self.booted = None, False, False, False
        self.beat, self.answer, self.box, self.missing = 0.0, None, {}, False
        self.starts = 0

    def lay_out(self, out, into):
        self.out, self.into = co.pdos(True, self.id, out.signals), co.pdos(False, self.id, into.signals)
        if max(len(self.out), len(self.into)) > 4:
            self.out = None
            raise NetworkError([f"line {self.spec['line']}: {self.name} needs more than 4 telegrams of 8 bytes in one direction"])
        need, period = self.network.need(), self.network.period
        if need > 0.8 * period:
            self.out = None
            raise NetworkError([f"line {self.spec['line']}: The bus is too slow. The signals of one cycle need up to {need:.1f} ms, and the CYCLE has {period} ms, "
                                "of which 80 % can be used. Raise CYCLE or BITRATE"])

    def place(self, is_out, k):
        pdo = next(p for p in reversed(self.out if is_out else self.into) if p.first <= k)
        at, bit = pdo.area.places[k - pdo.first]
        return f"0x{pdo.cob:03x}, byte {at}" + (f", bit {bit}" if bit is not None else "")

    @property
    def fits(self):
        return self.out is not None and self.present() == self.programs

    @property
    def detail(self):
        return f"{co.STATES[self.nmt] if self.nmt is not None and self.plc else 'switched off'}, heartbeat {self.network.beat} ms"

    def silence(self):
        self.quiet(True)
        self.quiet(False)

    def leave(self):
        """The node stops exchanging signals."""
        if self.nmt == co.OP:
            self.nmt = co.PREOP
            self.inbox.clear()
            self.quiet(False)

    def boot(self):
        self.leave()
        self.network.pending = [m for m in self.network.pending if m.sender is not self]       # what was waiting is forgotten
        self.nmt, self.book, self.errors, self.heard = co.PREOP, co.Dictionary(self.id), [], None
        self.network.send(self, co.BEAT + self.id, bytes([co.BOOT]), "bootup")

    def trouble(self, code, there):
        """An error appears or goes."""
        if there and code not in self.errors:
            self.errors.append(code)
            self.leave()
            self.network.send(self, co.EMCY + self.id, code.to_bytes(2, "little") + bytes([0x11 if code == co.NO_BEAT else 0x01]) + bytes(5), "error", kind="alarm")
        elif not there and code in self.errors:
            self.errors.remove(code)
            if not self.errors:
                self.network.send(self, co.EMCY + self.id, bytes(8), "good")


class CanopenNetwork(Network):
    title, roles, find, shape = "CANopen", ("Manager", "Node"), "SDO", "bus"
    order, max_bytes, link = "little", 32, 227       # 227: SocketCAN

    def __init__(self, *args):
        super().__init__(*args)
        self.pending, self.idle, self.alone, self.was = [], False, False, None
        self.last, self.busy, self.window, self.load = {}, 0.0, 0.0, 0.0
        task = lambda make, *a: SimpleNamespace(due=0.0, make=make, args=a, life=make(*a))      # noqa: E731
        self.bus = task(self.run_bus)
        # the nodes come first, so that they are switched on when the first telegram is sent
        self.tasks += [*(task(self.run_node, d) for d in self.devices), self.bus, task(self.run_cycle), task(self.run_heartbeat)]

    def make_stations(self):
        self.controller = Station(self, self.spec["controller"])
        self.controller.id = MANAGER
        self.period, self.bitrate, self.beat = self.spec["cycle"], self.spec["bitrate"], self.spec["heartbeat"]
        self.controller.where = f"node {MANAGER}, {self.bitrate} kbit/s, cable up to {co.LENGTHS[self.bitrate]} m"
        self.devices = []                            # need() looks at them
        self.devices += [Node(self, d, i) for i, d in enumerate(self.spec["devices"])]
        self.names = {s.id: s.name for s in (self.controller, *self.devices)}

    def restart(self, task, text):
        if isinstance(task, Node):
            super().restart(task, text)
        else:
            task.life = task.make(*task.args)

    def need(self):
        """ms on the bus for one cycle, at most"""
        pdos = [p for d in self.devices if d.out is not None for p in (*d.out, *(d.into or ()))]
        return (co.longest(0) + sum(co.longest(p.area.size) for p in pdos)) / self.bitrate

    # -- the bus -------------------------------------------------------------------------
    def there(self, station):
        """Connected and switched on"""
        return station.plc is not None if station is self.controller else station.reachable and station.nmt is not None

    def send(self, sender, ident, data, key, to="all", kind="setup", pdo=None, content=None):
        """content: what counts as news in a telegram that is sent again and again"""
        if not self.there(sender):
            return
        if kind == "cyclic":                         # a new value replaces one that is still waiting
            self.pending = [m for m in self.pending if m.ident != ident or m.kind != "cyclic"]
        self.pending.append(SimpleNamespace(sender=sender, ident=ident, frame=co.build(ident, data), key=key, to=to, kind=kind, pdo=pdo, content=content))
        if self.idle:
            self.idle, self.bus.due = False, self.t

    def run_bus(self):
        while True:
            if not self.pending:
                self.idle = True
                yield math.inf
                continue
            m = min(self.pending, key=lambda m: m.ident)              # all start together, the lowest identifier goes on
            self.pending.remove(m)
            if sum(self.there(s) for s in (self.controller, *self.devices)) < 2:
                if not self.alone and self.there(m.sender):
                    self.alone = True
                    self.record(co.build(co.NO_ACK, bytes(8)), "alone", m.sender.name, "", "alarm", (None, ()))
                yield 1
                continue
            self.alone = False
            others = tuple(sorted({x.ident for x in self.pending if x.sender is not m.sender}))
            self.record(m.frame, m.key, m.sender.name, m.to, m.kind, (m.pdo, others),
                        None if m.content is None else (self.last.setdefault(m.ident, {}), m.content))
            ms = co.wire(m.frame)[2] / self.bitrate
            self.busy += ms
            if self.t - self.window >= 1000:
                self.load, self.busy, self.window = self.busy / (self.t - self.window), 0.0, self.t
            yield ms
            ident, data = co.parse(m.frame)
            for s in (self.controller, *self.devices):                # everybody hears it
                if s is not m.sender and self.there(s):
                    if s is self.controller:
                        self.manager_hears(ident, data)
                    else:
                        self.node_hears(s, ident, data)

    # -- a node ----------------------------------------------------------------------------
    def run_node(self, d):
        due = math.inf                               # of the next heartbeat
        while True:
            if d.plc is None:
                d.nmt, due = None, math.inf
                yield TICK
                continue
            if d.nmt is None:
                d.boot()
            d.trouble(co.PLC_STOPPED, not d.runs)
            watch = d.book.number(0x1016, 1)
            if d.heard is not None and self.t - d.heard > (watch & 0xFFFF):
                d.trouble(co.NO_BEAT, True)
            every = d.book.number(0x1017)
            if not every:
                due = math.inf
            elif due == math.inf or self.t >= due:
                self.send(d, co.BEAT + d.id, bytes([d.nmt]), "heartbeat", kind="cyclic", content=d.nmt)
                due = self.t + every
            yield max(0.01, min(TICK, due - self.t))

    def node_hears(self, d, ident, data):
        if ident == co.NMT:
            if data[1] in (0, d.id):
                if data[0] == co.START:
                    d.nmt = co.OP
                elif data[0] == co.ENTER_PREOP:
                    d.leave()
                elif data[0] in (co.RESET_NODE, co.RESET_COMM):
                    d.boot()
        elif ident == co.SDO_ORDER + d.id:
            self.send(d, co.SDO_ANSWER + d.id, d.book.answer(data), d.step, self.controller.name)
        elif ident == co.BEAT + (d.book.number(0x1016, 1) >> 16) and ident != co.BEAT:
            d.heard = self.t
            d.trouble(co.NO_BEAT, False)
        elif d.nmt == co.OP and d.fits:
            k = d.book.pdo(True, ident)
            if ident == co.SYNC:
                self._node_sync(d)
            elif k is not None and k < len(d.out) and len(data) == d.out[k].area.size:
                d.inbox[k] = data

    def _node_sync(self, d):
        if len(d.inbox) == len(d.out):               # all telegrams of the last cycle have arrived
            d.give(d, [v for p in d.out for v in p.area.unpack(d.inbox[p.number])], d.spec["alive"], True)
            d.inbox.clear()
        values = d.take(d, d.spec["into"])
        for k in d.book.pdo(False):
            p = d.into[k]
            data = p.area.pack(values[p.first:p.first + len(p.area.signals)])
            self.send(d, p.cob, data, "into", self.controller.name, "cyclic", p, data)

    # -- the manager -------------------------------------------------------------------------
    def command(self, command, d=None, key="start"):
        content = {} if key != "reset" else dict(content=d.starts)                        # only the first of several attempts is news
        self.send(self.controller, co.NMT, bytes([command, d.id if d else 0]), key, d.name if d else "all", "alarm" if key == "lost" else "setup", **content)

    def run_heartbeat(self):
        before = None
        while True:
            c = self.controller
            if c.plc is None:
                before = None
                yield TICK
                continue
            if before is None:
                self.send(c, co.BEAT + c.id, bytes([co.BOOT]), "bootup")
            before = co.OP if c.runs else co.PREOP
            self.send(c, co.BEAT + c.id, bytes([before]), "heartbeat", kind="cyclic", content=before)
            yield self.beat

    def run_cycle(self):
        while True:
            c = self.controller
            active = [d for d in self.devices if d.ready and d.known == co.OP]
            if not c.runs:
                if active:
                    if c.plc is not None:
                        self.command(co.ENTER_PREOP, key="halt")
                    for d in active:
                        d.known = co.PREOP
                        d.quiet(True)
            elif active:
                self.send(c, co.SYNC, b"", "sync", kind="cyclic", content=b"")
                for d in active:
                    if not d.fits:
                        continue
                    values = d.take(c, d.spec["out"])
                    for p in d.out:
                        data = p.area.pack(values[p.first:p.first + len(p.area.signals)])
                        self.send(c, p.cob, data, "out", d.name, "cyclic", p, data)
                    if not d.into and not d.online:
                        d.online = True
                        d.give(c, [], d.spec["online"], True)
            yield self.period

    def manager_hears(self, ident, data):
        name, node = co.function_of(ident)
        d = next((d for d in self.devices if d.id == node), None)
        if d is None:
            return
        if name == "HB":
            d.beat = self.t
            if data[0] == co.BOOT:
                d.booted, d.fault = True, False
                d.due = self.t                       # wakes live()
            else:
                d.known = data[0]
                if d.known != co.OP:
                    self._mute(d)
        elif name == "SDO":
            d.answer = data
            d.due = self.t
        elif name == "EMCY":
            d.fault = data[:2] != bytes(2)
            if d.fault:
                d.known = co.PREOP
                self._mute(d)
        elif d.ready and d.known == co.OP and d.fits and self.controller.runs:
            p = next((p for p in d.into if p.cob == ident), None)
            if p and len(data) == p.area.size:
                d.box[p.number] = data
                if len(d.box) == len(d.into):
                    d.online = True
                    d.give(self.controller, [v for p in d.into for v in p.area.unpack(d.box[p.number])], d.spec["online"], True)
                    d.box.clear()

    @staticmethod
    def _mute(d):
        d.box.clear()
        if d.online:
            d.quiet(True)

    # -- the manager: starting a node ------------------------------------------------------------
    def live(self, d):
        while True:
            d.ready = False
            self._mute(d)
            if self.controller.plc is None:
                d.state, d.text, d.known = "wait", f"PLC {self.controller.name} is not there yet", None
                yield 100
                continue
            try:
                d.check()
            except NetworkError as e:
                if d.known == co.OP:                 # the node must not go on with the last values
                    self.command(co.ENTER_PREOP, d, "halt")
                    d.known = co.PREOP
                d.state, d.text = "error", "\n".join(e.args[0])
                yield 300
                continue
            d.state = "search"
            d.text = "" if d.reachable else "The cable is unplugged" if d.plc else f"PLC {d.name} is not there yet"
            d.booted, d.known = False, None
            self.command(co.RESET_COMM, d, "lost" if d.missing else "reset")
            d.missing = False
            yield from self._wait(lambda: d.booted, RETRY)
            if not d.booted:
                continue
            d.state, d.text = "connect", ""
            try:
                yield from self._start(d)
                d.state = "data"
                yield from self._watch(d)
            except Lost:
                pass

    def _wait(self, there, ms):
        end = self.t + ms
        while not there() and self.t < end - 1e-6:
            yield max(end - self.t, 0.001)

    def _start(self, d):
        try:
            d.check()                                # the PLC may have come only now
        except NetworkError:
            raise Lost from None
        if not d.fits:
            raise Lost
        d.booted, d.beat, d.starts = False, self.t, d.starts + 1
        yield from self._sdo(d, "type", co.read_order(0x1000, 0))
        yield from self._sdo(d, "vendor", co.read_order(0x1018, 1))
        yield from self._sdo(d, "watch", co.write_order(0x1016, 1, 4, MANAGER << 16 | 2 * self.beat))
        yield from self._sdo(d, "beat", co.write_order(0x1017, 0, 2, self.beat))
        for p in (*d.out, *d.into):
            for entry in p.setup():
                yield from self._sdo(d, "pdo", co.write_order(*entry))
        d.known, d.beat, d.ready = co.PREOP, self.t, True

    def _sdo(self, d, step, data):
        d.answer, d.step = None, step
        self.send(self.controller, co.SDO_ORDER + d.id, data, step, d.name)
        yield from self._wait(lambda: d.answer is not None, ANSWER)
        if d.answer is None or d.answer[0] == 0x80 or d.booted:
            raise Lost

    def _watch(self, d):
        """The node is set up. Ends when it has to be set up again."""
        before = [a.signals for a in d.areas]
        while self.controller.plc is not None and not d.booted:
            if self.t - d.beat > 2 * self.beat:
                d.missing = True
                return
            if d.present() != d.programs:            # another program was loaded
                try:
                    d.check()
                    if [a.signals for a in d.areas] != before:
                        return
                except NetworkError:
                    return
            if d.known == co.PREOP and not d.fault and self.controller.runs:
                self.command(co.START, d)
                d.known = co.OP
            yield TICK

    # -- for the viewer ------------------------------------------------------------------------------
    def explain(self, rec):
        pdo, others = rec.layout
        about = ABOUT[rec.key]
        if rec.key in STEPS and not (rec.key == "bootup" and rec.a == self.controller.name):
            about = f"Step {STEPS.index(rec.key) + 1} of {len(STEPS)} of the start of a node. {about}"
        return co.explain(rec.frame, pdo, others, self.bitrate, self.names, self.text_of), *self.summary(rec), about

    def summary(self, rec):
        pdo = rec.layout[0]
        ident, data = co.parse(rec.frame)
        if rec.key == "lost":
            info = f"No heartbeat of {co.node_text(data[1], self.names)} for {2 * self.beat} ms. {co.say(rec.frame, self.names)}"
        elif pdo is None:
            info = co.say(rec.frame, self.names)
        else:
            values, old = pdo.area.unpack(data), None
            if rec.before and rec.before[1][0].area.signals == pdo.area.signals:
                old = pdo.area.unpack(co.parse(rec.before[0])[1])
            changes = [f"{s[0]} = {self.text_of(v, s[2])}" for k, (s, v) in enumerate(zip(pdo.area.signals, values)) if old and old[k] != v]
            info = ", ".join(changes) or f"{pdo.name} of {co.node_text(ident & 0x7F, self.names)}"
        return co.protocol_of(ident), info

    def size(self, rec):
        return len(rec.frame) - 8                    # the data bytes, as usual for CAN

    def state(self):
        return dict(super().state(), note=f"bus load {100 * self.load:.0f} %")

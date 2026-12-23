"""A simulated EtherCAT network: one telegram runs through all slaves and comes back to the master."""
from types import SimpleNamespace

from . import ethercat as ec
from .network import Device, Network, NetworkError, Station

ABOUT = {
    "address": "The master counts the slaves by their place in the line and gives each one a station address. No slave needs a switch or a name for this.",
    "state": "The master asks in which state the slave is and whether it reports an error.",
    "acknowledge": "The slave had switched itself off with an error, for example because its watchdog had expired. The master acknowledges the error and starts the slave again from INIT.",
    "eeprom": "The master orders the slave to read from its EEPROM. There stands who it is.",
    "identity": "The slave gives its vendor and product number. A real master compares them with its configuration, so that nobody can mix up two devices.",
    "preop": "First step: from INIT to PREOP. From now on the slave can be set up.",
    "sync": "The sync managers divide the memory of the slave into outputs and inputs.",
    "watchdog": "How long the slave may wait for new outputs. After that it switches them to 0 by itself, without the master.",
    "fmmu": "The slave learns which bytes of the common process image belong to it. This is why it can later pick its data out of a passing telegram.",
    "safeop": "Second step: SAFEOP. Cyclic data starts. The inputs already count, the outputs still stay at 0.",
    "op": "Last step: OP. Now the outputs work, too.",
    "ready": "The master checks whether the slave has really reached OP.",
    "send": "The cyclic telegram, on its way out. It holds the outputs for all slaves and empty places for their inputs. There is only this one telegram, however many slaves there are.",
    "back": "The same telegram, back at the master. While it passed through, every slave has taken its outputs, put in its inputs, and added to the working counter.",
    "failed": "The telegram came back, but a working counter is too small: a slave has not done its work. The master notices it in the same cycle, sets the received values to 0, and does not wait for a watchdog.",
    "lost": "This telegram did not come back at all: the first cable is interrupted, or the first slave is switched off. The slaves behind it notice it when their watchdog expires.",
}
STEPS = ("address", "state", "eeprom", "identity", "preop", "sync", "watchdog", "fmmu", "safeop", "op", "ready")
PAUSE = 1                                            # ms between two orders while starting


class Lost(Exception):
    """A slave does not answer."""


class Slave(Device):
    def __init__(self, network, spec, number):
        super().__init__(network, spec, number)
        self.esc = ec.SlaveController()
        self.address, self.logical = 1001 + number, ec.LOGICAL + number * ec.STRIDE
        self.where = f"slave {number + 1}, address {self.address}"
        self.seen = self.mapped = self.operating = False           # what the master knows: is in the line, has cyclic data, is in OP

    def lay_out(self, out, into):
        self.out, self.into = ec.Side(out), ec.Side(into)

    def place(self, is_out, k):
        at, bit = (self.out if is_out else self.into).area.places[k]
        return hex(self.logical + 1 + at + (0 if is_out else self.out.size)) + (f".{bit}" if bit is not None else "")

    @property
    def detail(self):
        state = ec.state_text(self.esc.state) if self.plc else "switched off"
        return f"{state}, watchdog {self.watchdog} ms"

    def silence(self):
        self.quiet(True)
        self.quiet(False)

    def forget(self):
        """The master side: this slave does not answer."""
        self.mapped = self.operating = False
        self.quiet(True)


class EthercatNetwork(Network):
    title, roles, find, shape = "EtherCAT", ("Master", "Slave"), "LRW", "chain"
    order, max_bytes = "little", 700                 # so that both directions of a slave fit into one telegram

    def __init__(self, *args):
        super().__init__(*args)
        self.last = {}
        self.cycle = SimpleNamespace(due=0.0, life=self.run_cycle())
        self.tasks.append(self.cycle)

    def make_stations(self):
        self.controller = Station(self, self.spec["controller"])
        self.controller.mac = bytes([2, 0, 0, 0, 0, 1])
        self.period = self.spec["cycle"]
        self.controller.where = f"cycle {self.period} ms"
        self.devices = [Slave(self, d, i) for i, d in enumerate(self.spec["devices"])]

    def restart(self, task, text):
        if task is self.cycle:
            task.life = self.run_cycle()
        else:
            super().restart(task, text)

    # -- the line ----------------------------------------------------------------------
    def pass_through(self, frame):
        """The telegram runs through the slaves up to the first interruption, and back. -> (telegram, ms) or (None, 0)"""
        orders = ec.parse(frame)
        frame, reached, cyclic = bytearray(frame), 0, any(order.cmd == ec.LRW for order in orders)
        for d in self.devices:
            if d.plc is None:
                d.esc.reset()                        # switched off
        for d in self.devices:
            if not d.reachable:
                break
            reached += 1
            fits = d.out is not None and d.present() == d.programs
            if cyclic and fits and d.esc.state & 15 >= ec.SAFEOP:
                values = d.take(d, d.spec["into"])
                at = ec.in_ram(d.out.size)
                d.esc.ram[at:at + d.into.size] = d.into.pack(values, d.runs)
            if d.esc.process(frame, self.t, orders) and fits and d.esc.state == ec.OP:
                values, good = d.out.unpack(d.esc.ram[ec.OUT_RAM:ec.OUT_RAM + d.out.size])
                d.give(d, values, d.spec["alive"], good)
        if not reached:
            return None, 0
        frame[6] |= 2
        return bytes(frame), (len(frame) + 24) * 0.00008 + reached * 0.001       # 100 Mbit/s, about 1 us for each slave

    # -- the master: cyclic telegram ------------------------------------------------------
    def run_cycle(self):
        while True:
            start = self.t
            for d in self.devices:
                if d.plc and d.esc.check_watchdog(self.t):
                    d.quiet(False)
            if self.controller.plc is None:
                for d in self.devices:
                    d.seen = False
                    if d.mapped:
                        d.forget()
            else:
                yield from self._telegrams()
            yield max(0.1, self.period - (self.t - start))

    def _telegrams(self):
        """As many telegrams as the process image needs. The last one asks for the state of all slaves."""
        groups, room = [[]], ec.MAX_PAYLOAD - 14
        for d in self.devices:
            if d.mapped:
                need = 12 + d.out.size + d.into.size
                if need > room:
                    groups.append([])
                    room = ec.MAX_PAYLOAD - 14
                groups[-1].append(d)
                room -= need
        for k, group in enumerate(groups):
            image = {d.logical: ec.Block(d.name, d.out, d.into) for d in group}
            sides = [d.out.pack(d.take(self.controller, d.spec["out"]), self.controller.runs) for d in group]
            orders = [(ec.LRW, d.logical.to_bytes(4, "little"), side + bytes(d.into.size)) for d, side in zip(group, sides)]
            if k == len(groups) - 1:
                orders.append((ec.BRD, ec.at_position(0, ec.AL_STATUS), bytes(2)))
            frame = ec.build(self.controller.mac, orders, self.count)
            back, ms = self.pass_through(frame)
            gone = back is None and any(d.mapped for d in group)
            self.record(frame, "lost" if gone else "send", self.controller.name, "all slaves", "alarm" if gone else "cyclic", (image, False),
                        (self.last, (k, tuple(image), sides)))
            if back is None:
                self.last.pop("back", None)
                for d in self.devices:
                    d.seen = False
                    if d.mapped:
                        d.forget()
                return
            yield ms
            answers, wrong = ec.parse(back), False
            received = []
            for d, a in zip(group, answers):
                received.append(a.data[d.out.size:] if a.wkc == 3 else b"")
                if a.wkc != 3:
                    wrong = True
                    d.forget()
                elif d.present() == d.programs:
                    values, good = d.into.unpack(a.data[d.out.size:])
                    d.online = good and d.operating
                    d.give(self.controller, values, d.spec["online"], d.online)
            content = (k, tuple(image), received, answers[-1].data if k == len(groups) - 1 else None, [a.wkc for a in answers])
            if k == len(groups) - 1:
                for d in self.devices:
                    d.seen = d.number < answers[-1].wkc
            self.record(back, "failed" if wrong else "back", "all slaves", self.controller.name, "alarm" if wrong else "cyclic", (image, True),
                        (self.last, content))

    # -- the master: starting a slave --------------------------------------------------------
    def live(self, d):
        while True:
            if self.controller.plc is None:
                d.state, d.text = "wait", f"PLC {self.controller.name} is not there yet"
                yield 100
                continue
            try:
                d.check()
            except NetworkError as e:
                d.state, d.text = "error", "\n".join(e.args[0])
                yield 300
                continue
            d.state, broken = "search", next((x for x in self.devices[:d.number + 1] if not x.reachable), None)
            d.text = "" if broken is None else ("The cable is unplugged" if broken.plc else f"PLC {broken.name} is not there yet") if broken is d \
                else f"The line is interrupted before {broken.name}"
            if not d.seen or broken:
                yield 20
                continue
            d.state = "connect"
            try:
                yield from self._start(d)
                d.state = "data"
                before = [a.signals for a in d.areas]
                while d.mapped:
                    if d.present() != d.programs:    # another program was loaded
                        try:
                            d.check()
                            fits = [a.signals for a in d.areas] == before
                        except NetworkError:
                            fits = False
                        if not fits:
                            break
                    yield 5
            except Lost:
                pass
            d.forget()
            yield 50

    def _start(self, d):
        fixed = lambda register: ec.at_address(d.address, register)      # noqa: E731
        want = lambda state: (ec.FPWR, fixed(ec.AL_CONTROL), bytes([state, 0]))      # noqa: E731
        yield from self._order(d, "address", ec.APWR, ec.at_position(d.number, ec.ADDRESS), d.address.to_bytes(2, "little"))
        state = yield from self._order(d, "state", ec.FPRD, fixed(ec.AL_STATUS), bytes(6))
        if state[0] != ec.INIT:
            yield from self._order(d, "acknowledge", *want(ec.INIT | ec.FAULT))
        yield from self._order(d, "eeprom", ec.FPWR, fixed(ec.EEPROM), bytes([0, 1, 8, 0, 0, 0]))
        yield from self._order(d, "identity", ec.FPRD, fixed(ec.EEPROM), bytes(14))
        yield from self._order(d, "preop", *want(ec.PREOP))
        yield from self._order(d, "sync", ec.FPWR, fixed(ec.SYNC), ec.sync_managers(d.out.size, d.into.size))
        yield from self._order(d, "watchdog", ec.FPWR, fixed(ec.DOG_TIME), (d.watchdog * 10).to_bytes(2, "little"))
        yield from self._order(d, "fmmu", ec.FPWR, fixed(ec.FMMU), ec.memory_units(d.logical, d.out.size, d.into.size))
        yield from self._order(d, "safeop", *want(ec.SAFEOP))
        d.mapped = True
        yield 2 * self.period                        # valid outputs have to be there before OP
        yield from self._order(d, "op", *want(ec.OP))
        state = yield from self._order(d, "ready", ec.FPRD, fixed(ec.AL_STATUS), bytes(6))
        if state[0] != ec.OP:
            raise Lost
        d.operating = True

    def _order(self, d, key, cmd, address, data):
        """One order to one slave. -> the data that comes back"""
        frame = ec.build(self.controller.mac, [(cmd, address, data)], self.count)
        self.record(frame, key, self.controller.name, d.name, "setup", ({}, False))
        back, ms = self.pass_through(frame)
        if back is None:
            raise Lost
        yield ms
        self.record(back, key, d.name, self.controller.name, "setup", ({}, True))
        answer = ec.parse(back)[0]
        if not answer.wkc:
            raise Lost
        yield PAUSE
        return answer.data

    # -- for the viewer ------------------------------------------------------------------------
    def explain(self, rec):
        image, back = rec.layout
        about = ABOUT[rec.key]
        if rec.key in STEPS:
            about = f"Step {STEPS.index(rec.key) + 1} of {len(STEPS)} of the start of a slave, {'the answer' if back else 'the order'}. {about}"
        return ec.explain(rec.frame, image, back, self.text_of)[0], *self.summary(rec), about

    def summary(self, rec):
        image, back = rec.layout
        info = ""
        if rec.kind == "alarm":
            names = [b.name for b, a in zip(image.values(), ec.parse(rec.frame)) if a.wkc != 3]
            info = "Lost: the telegram does not come back" if rec.key == "lost" else f"No answer from {' and '.join(names)}: working counter too small"
        elif rec.before and rec.before[1][0].keys() == image.keys():         # name what has changed
            old, new = self._content(*rec.before), self._content(rec.frame, rec.layout)
            info = ", ".join(f"{k} = {v}" for k, v in new.items() if old.get(k) != v)
        elif rec.kind == "cyclic":
            names = ", ".join(b.name for b in image.values())
            info = names and f"Process data {'from' if back else 'for'} {names}"
        return "ECAT", info or ec.explain(rec.frame, image, back, self.text_of)[2]

    def _content(self, frame, layout):
        image, back = layout
        found = {}
        for a in ec.parse(frame):
            block = image.get(int.from_bytes(a.address, "little")) if a.cmd == ec.LRW else None
            if block:
                side, data = (block.into, a.data[block.out.size:]) if back else (block.out, a.data)
                found[f"PLC of {block.name}" if back else "PLC of the master"] = "RUN" if data[0] & 1 else "STOP"
                values = side.area.unpack(data[1:])
                found.update((s[0], self.text_of(v, s[2])) for v, s in zip(values, side.area.signals))
            elif a.cmd == ec.BRD and back:
                found["state of the slaves"] = ec.state_text(a.data[0])
                found["slaves in the line"] = str(a.wkc)
        return found

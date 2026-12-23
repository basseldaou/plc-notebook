"""Virtual networks between the PLCs of the runtime.

A network is simulated telegram by telegram on its own clock: the sender builds the bytes, the receiver reads its values
from them. What the wire shows is therefore exactly what the PLCs have exchanged. This file holds what all protocols
share; net_profinet.py, net_ethercat.py, net_canopen.py and net_modbus.py hold how each one works.
"""
import base64
import json
import math
import re
import struct
import threading
import time
from collections import deque, namedtuple

from .engine.library import fmt_value
from .wire import Area, size_of

KEPT, KEPT_STEADY = 5_000, 20_000                    # telegrams: with news / cyclic ones that repeat the same values
MAX_LAG_MS = 1000                                    # later than this (computer asleep): the network clock stood still
BATCH = 400
# kind: setup, cyclic or alarm. layout: what stands where in a cyclic telegram. before: (frame, layout) of the last one with other values
Record = namedtuple("Record", "no t frame key a b kind layout before")


class NetworkError(Exception):
    """Something in the NETWORK does not fit the PLCs. args[0]: list of messages"""


class Station:
    where = ""                                       # address, for the viewer

    def __init__(self, network, name):
        self.network, self.name, self.key = network, name, name.upper()

    @property
    def plc(self):
        """The PLC with this name in the runtime, or None: then this station is switched off."""
        return self.network.plcs.get(self.key)

    @property
    def runs(self):
        return self.plc is not None and self.plc.state == "RUN"


class Device(Station):
    """A partner of the controller. Subclasses know the layout of the telegrams."""
    detail = ""                                      # for the viewer

    def __init__(self, network, spec, number):
        super().__init__(network, spec["name"])
        self.spec, self.number, self.update, self.watchdog = spec, number, spec["update"], spec["watchdog"]
        self.plugged, self.online = True, False
        self.state, self.text = "wait", ""           # wait, search, connect, data, error
        self.due, self.life, self.programs = 0.0, network.live(self), None
        self.out = self.into = None                  # set by lay_out
        self.last = {}

    @property
    def reachable(self):
        return self.plugged and self.plc is not None

    def lines(self):
        """[(sender, receiver, [signals])]"""
        c = self.network.controller
        return [(c, self, self.spec["out"]), (self, c, self.spec["into"])]

    def check(self):
        """Do the signals fit the PLCs that are there? Builds the layout if both are. Raises NetworkError."""
        wrong, areas, c = [], [], self.network.controller

        def type_of(station, path, line, target):
            """-> type, None if the PLC is not there, "" if it does not fit"""
            plc = station.plc
            if plc is None:
                return None
            name = f"{station.name}.{path}"
            try:
                ts = plc._type(path)
                if ts.startswith(("FB:", "ITF:", "ARRAY")) or not ts or size_of(ts) is None:
                    raise ValueError(f"{name} cannot be sent. Possible are BOOL, numbers, TIME and enums, for example one element of an array")
                if target and re.split(r"[.\[]", path)[0].upper() in plc.constants:
                    raise ValueError(f"{name} is a CONSTANT")
                return ts
            except Exception as e:                   # unknown name or index, or one of the above
                text = str(e)
                wrong.append(f"line {line}: " + (text if name in text else f"{station.name}: {text}"))
                return ""
        for sender, receiver, signals in self.lines():
            rows = []
            for source, goal, line in signals:
                a, b = type_of(sender, source, line, False), type_of(receiver, goal, line, True)
                if a and b and a != b:
                    kind = [t.split(":")[-1] for t in (a, b)]
                    wrong.append(f"line {line}: {sender.name}.{source} is {kind[0]}, but {receiver.name}.{goal} is {kind[1]}. Both must have the same type")
                rows.append((f"{sender.name}.{source}", f"{receiver.name}.{goal}", a or b or "BOOL"))
            areas.append(Area(rows, self.network.order))
            if areas[-1].size > self.network.max_bytes:
                wrong.append(f"line {self.spec['line']}: {self.name} exchanges more than {self.network.max_bytes} bytes in one direction")
        for station, names in ((c, self.spec["online"]), (self, self.spec["alive"])):
            for path, line in names:
                if type_of(station, path, line, True) not in (None, "", "BOOL"):
                    wrong.append(f"line {line}: {station.name}.{path} must be a BOOL for ONLINE")
        if wrong:
            raise NetworkError(wrong)
        self.programs = self.present()
        if all(self.programs):
            self.areas = areas                       # controller to device, device to controller
            self.lay_out(*areas)

    def present(self):
        """The two programs. A download exchanges them."""
        return [s.plc and s.plc.plc for s in (self.network.controller, self)]

    # -- values --------------------------------------------------------------------
    @staticmethod
    def take(station, signals):
        plc = station.plc
        with plc.lock:                               # between two cycles, so all values belong together
            return [plc._now(source)[0] for source, _, _ in signals]

    def give(self, station, values, flags, good):
        """What a station has received. flags: its variables for ONLINE"""
        plc = station.plc
        if plc is None:
            return
        signals = self.spec["into" if station is not self else "out"]
        with plc.lock:
            for (_, goal, _), v in zip(signals, values):
                plc.plc.set(goal, v)
            for path, _ in flags:
                plc.plc.set(path, good)

    def quiet(self, master):
        """One side gets nothing any more and works with 0. master: the side of the controller"""
        station, flags = (self.network.controller, "online") if master else (self, "alive")
        if master:
            self.online = False
        if self.out is not None and station.plc is not None and station.plc.plc in (self.programs or ()):
            self.give(station, self.areas[master].zeros(), self.spec[flags], False)


class Network:
    """One network. It lives in the runtime, like the PLCs."""
    order, max_bytes, link = "big", 1000, 1          # link: kind of network in a file for Wireshark, 1: Ethernet

    def __init__(self, spec, plcs, owner, digest):
        self.spec, self.plcs, self.owner, self.digest = spec, plcs, owner, digest
        self.name, self.lock = spec["name"], threading.RLock()
        self.t, self.count = 0.0, 0
        self.make_stations()
        wrong = []
        for d in self.devices:
            try:
                d.check()
            except NetworkError as e:
                wrong += e.args[0]
        if wrong:
            raise NetworkError(wrong)
        self.tasks = [*self.devices]                 # each has: due (ms) and life (a generator that yields the ms until it goes on)
        self.news, self.steady = deque(maxlen=KEPT), deque(maxlen=KEPT_STEADY)
        self.base, self.closed = time.perf_counter() * 1000, False
        self.started = time.time()

    def start(self):
        for d in self.devices:
            d.silence()
        self.thread = threading.Thread(target=self._loop, name=f"net-{self.name}", daemon=True)
        self.thread.start()

    def close(self):
        with self.lock:
            self.closed = True
            for d in self.devices:
                d.silence()

    # -- clock ---------------------------------------------------------------------
    def _loop(self):
        while not self.closed:
            time.sleep(min(self.poll(), 50) / 1000)

    def poll(self):
        """Send everything that is due. -> ms until the next telegram"""
        with self.lock:
            for _ in range(BATCH):
                now = time.perf_counter() * 1000 - self.base
                d = min(self.tasks, key=lambda d: d.due)
                if self.closed or d.due > now:
                    return max(d.due - now, 0.2)
                if now - d.due > MAX_LAG_MS:
                    self.base += now - d.due
                self.t = d.due
                try:
                    d.due += next(d.life)
                except Exception as e:               # keep the network alive; the viewer shows the message
                    d.due += 1000
                    self.restart(d, f"Internal error: {type(e).__name__}: {e}")
            return 0.2

    def restart(self, task, text):
        """After an internal error: begin again."""
        task.state, task.text, task.life = "error", text, self.live(task)

    # -- the wire ----------------------------------------------------------------------
    def record(self, frame, key, a, b, kind, layout=None, repeats=None):
        """repeats: (dictionary with the last telegrams, what counts as content), to recognize a repetition"""
        self.count += 1
        news, before = True, None
        if repeats:
            last, content = repeats
            old, before = last.get(key, (None, None))
            news = old != content
            last[key] = content, (frame, layout)
        (self.news if news else self.steady).append(Record(self.count, self.t, frame, key, a, b, kind, layout, before if news else None))

    def telegrams(self, since, what, limit):
        """The newest telegrams after number since. what: all, news (without repetitions) or setup (without cyclic data)"""
        with self.lock:
            found = []
            for store in (self.news, self.steady) if what == "all" else (self.news,):
                n = 0
                for rec in reversed(store):
                    if rec.no <= since or n >= limit:
                        break
                    if what == "setup" and rec.kind == "cyclic":
                        continue
                    found.append(rec)
                    n += 1
            found.sort(key=lambda rec: rec.no)
            rows = []
            for rec in found[-limit:]:
                protocol, info = self.summary(rec)              # not explain: that takes ten times as long
                rows.append([rec.no, round(rec.t, 4), rec.a, rec.b, protocol, self.size(rec), info, rec.kind])
            return dict(rows=rows, last=self.count, state=self.state())

    def size(self, rec):
        return len(rec.frame)

    def text_of(self, value, ts):
        enums = {k: v for p in list(self.plcs.values()) if p.plc for k, v in p.plc.enums.items()} if ts.startswith("ENUM:") else {}
        return fmt_value(value, ts, enums)

    def telegram(self, number):
        with self.lock:
            rec = next((r for store in (self.news, self.steady) for r in store if r.no == number), None)
            if rec is None:
                raise NetworkError(["This telegram is no longer stored"])
            fields, protocol, info, about = self.explain(rec)
            return dict(no=rec.no, time=rec.t, hex=rec.frame.hex(), fields=fields, protocol=protocol, info=info, about=about)

    def pcap(self):
        """All stored telegrams as a file for Wireshark, base64"""
        with self.lock:
            out = [struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, self.link)]
            for rec in sorted([*self.news, *self.steady], key=lambda r: r.no):
                fraction, whole = math.modf(self.started + rec.t / 1000)
                out.append(struct.pack("<IIII", int(whole), int(fraction * 1e6), len(rec.frame), len(rec.frame)) + rec.frame)
            return base64.b64encode(b"".join(out)).decode()

    # -- for the viewer --------------------------------------------------------------------
    def plug(self, device, on):
        with self.lock:
            d = next((d for d in self.devices if d.key == device.upper()), None)
            if d is None:
                raise NetworkError([f"There is no device {device} in network {self.name}"])
            d.plugged = bool(on)

    def state(self):
        with self.lock:
            def card(s, role):
                return dict(name=s.name, role=role, where=s.where, plc=s.plc.state if s.plc else "")
            devices = []
            for d in self.devices:
                signals = []
                for sender, receiver, lines in d.lines():
                    for k, (source, goal, _) in enumerate(lines):
                        value, kind, place = "", "", ""
                        if d.out is not None:
                            is_out = receiver is d
                            kind, place = d.areas[not is_out].signals[k][2].split(":")[-1], d.place(is_out, k)
                            try:
                                value = receiver.plc.plc.fmt(goal) if receiver.plc else ""
                            except Exception:        # the new program does not have it any more
                                value = "?"
                        signals.append([f"{sender.name}.{source}", f"{receiver.name}.{goal}", kind, value, place])
                devices.append(dict(card(d, self.roles[1]), state=d.state, text=d.text, plugged=d.plugged, online=d.online, detail=d.detail, signals=signals))
            return dict(name=self.name, protocol=self.spec["protocol"], title=self.title, find=self.find, shape=self.shape,
                        controller=card(self.controller, self.roles[0]), devices=devices, time=self.t, count=self.count)


def make_network(spec, *args):
    from .net_canopen import CanopenNetwork
    from .net_ethercat import EthercatNetwork
    from .net_modbus import ModbusNetwork
    from .net_profinet import ProfinetNetwork
    return {"PROFINET": ProfinetNetwork, "ETHERCAT": EthercatNetwork, "CANOPEN": CanopenNetwork, "MODBUS": ModbusNetwork}[spec["protocol"]](spec, *args)


def digest(spec):
    """Two networks with the same digest work the same. Line numbers do not matter."""
    plain = dict(spec, devices=[{k: ([s[:-1] for s in v] if isinstance(v, list) else v) for k, v in d.items() if k != "line"} for d in spec["devices"]])
    return json.dumps(plain, sort_keys=True)

"""Virtual networks between the PLCs of the runtime.

A network is simulated telegram by telegram on its own clock: the sender builds the bytes, the receiver reads its values
from them. What the wire shows is therefore exactly what the PLCs have exchanged.
"""
import base64
import json
import math
import re
import struct
import threading
import time
import uuid
from collections import deque

from . import profinet as pn
from .engine.library import fmt_value

KEPT, KEPT_STEADY = 5_000, 20_000                    # telegrams: with news / cyclic ones that repeat the same values
MAX_LAG_MS = 1000                                    # later than this (computer asleep): the network clock stood still
BATCH = 400
ABOUT = {
    "identify": "The controller calls into the network: \"Who has this name?\" It knows only the name of the device, no address. Without an answer it asks again every second.",
    "identified": "The device with this name answers. Now the controller knows its hardware address (MAC).",
    "set_ip": "The controller gives the device an IP address. Nobody has to enter it at the device.",
    "set_done": "The device has taken over the IP address.",
    "arp": "Before the first IP telegram, the controller checks which hardware address belongs to the new IP address. This also shows whether two stations have the same one.",
    "arp_reply": "The device answers with its hardware address.",
    "connect": "The controller opens the connection. It says which modules it expects, which bytes hold which data, how often both sides send, and when a connection counts as lost.",
    "connected": "The device agrees. It confirms the frame IDs, the short numbers by which both recognize the cyclic telegrams.",
    "prm_end": "The controller has no more parameters for the device.",
    "prm_done": "The device confirms this and prepares its data.",
    "ready": "Now the device calls the controller: \"I am ready.\" The roles are exchanged for this one call.",
    "ready_done": "The controller confirms. The start is complete, and the cyclic data exchange begins.",
    "out": "Cyclic data from the controller to the device. It comes again and again, without a request and without an answer. If one is lost, the next one is already on its way.",
    "into": "Cyclic data from the device to the controller.",
    "abort": "The controller has received nothing from the device for the whole watchdog time. It ends the connection, sets the received values to 0, and looks for the device again.",
}
STEPS = ("identify", "identified", "set_ip", "set_done", "arp", "arp_reply", "connect", "connected", "prm_end", "prm_done", "ready", "ready_done")


class NetworkError(Exception):
    """Something in the NETWORK does not fit the PLCs. args[0]: list of messages"""


class Station:
    def __init__(self, network, name, number):
        self.network, self.name, self.key = network, name, name.upper()
        self.mac = bytes([2, 0, 0, 0, 0, number])    # 02: an address given by software, no manufacturer has it
        self.ip = bytes([192, 168, 0, number])
        self.station = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "plc"      # PROFINET allows only these characters

    @property
    def plc(self):
        """The PLC with this name in the runtime, or None: then this station is switched off."""
        return self.network.plcs.get(self.key)

    @property
    def runs(self):
        return self.plc is not None and self.plc.state == "RUN"


class Device(Station):
    def __init__(self, network, spec, number):
        super().__init__(network, spec["name"], number)
        self.spec, self.update, self.watchdog = spec, spec["update"], spec["watchdog"]
        self.plugged, self.online = True, False
        self.state, self.text = "wait", ""           # wait, search, connect, data, error
        self.due, self.life, self.programs = 0.0, network.live(self), None
        self.out = self.into = None                  # Cyclic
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
                if ts.startswith(("FB:", "ITF:", "ARRAY")) or not ts or pn.size_of(ts) is None:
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
            areas.append(pn.Area(rows))
            if areas[-1].size > pn.MAX_DATA - 4:
                wrong.append(f"line {self.spec['line']}: {self.name} exchanges more than {pn.MAX_DATA - 4} bytes in one direction")
        for station, names in ((c, self.spec["online"]), (self, self.spec["alive"])):
            for path, line in names:
                if type_of(station, path, line, True) not in (None, "", "BOOL"):
                    wrong.append(f"line {line}: {station.name}.{path} must be a BOOL for ONLINE")
        if wrong:
            raise NetworkError(wrong)
        self.programs = self.present()
        if all(self.programs):
            number = self.network.devices.index(self) if self in self.network.devices else 0
            self.out, self.into = (pn.Cyclic(*areas, is_out, 0x8000 + number) for is_out in (True, False))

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

    def silence(self):
        """No connection: both sides work with 0."""
        self.online = False
        for station, layout, flags in ((self.network.controller, self.into, self.spec["online"]), (self, self.out, self.spec["alive"])):
            if layout is not None and station.plc is not None and station.plc.plc in (self.programs or ()):
                self.give(station, layout.area.zeros(), flags, False)


class Network:
    """One network. It lives in the runtime, like the PLCs."""

    def __init__(self, spec, plcs, owner, digest):
        self.spec, self.plcs, self.owner, self.digest = spec, plcs, owner, digest
        self.name, self.lock = spec["name"], threading.RLock()
        self.controller = Station(self, spec["controller"], 1)
        self.devices = []
        for i, d in enumerate(spec["devices"]):
            self.devices.append(Device(self, d, 2 + i))
        wrong = []
        for d in self.devices:
            try:
                d.check()
            except NetworkError as e:
                wrong += e.args[0]
        if wrong:
            raise NetworkError(wrong)
        self.t, self.count, self.session = 0.0, 0, 0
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
                d = min(self.devices, key=lambda d: d.due)
                if self.closed or d.due > now:
                    return max(d.due - now, 0.2)
                if now - d.due > MAX_LAG_MS:
                    self.base += now - d.due
                self.t = d.due
                try:
                    d.due += next(d.life)
                except Exception as e:               # keep the network alive; the viewer shows the message
                    d.state, d.text = "error", f"Internal error: {type(e).__name__}: {e}"
                    d.life, d.due = self.live(d), d.due + 1000
            return 0.2

    # -- life of a connection --------------------------------------------------------
    def live(self, d):
        """Everything that happens between the controller and one device. Yields the ms until the next event."""
        c, given = None, bytes(4)                    # given: the IP address of the device
        while True:
            c = self.controller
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
            xid = 0x01000000 + self.count
            self.send(c, d, "identify", pn.dcp_identify(c.mac, d.station, xid))
            yield 1
            if not d.reachable:
                given = bytes(4) if d.plc is None else given      # switched off: the address is forgotten
                yield 999
                continue
            d.text = ""
            self.send(d, c, "identified", pn.dcp_identified(c.mac, d.mac, d.station, given, xid))
            d.state = "connect"
            self.session += 1
            rel = pn.Relation(self.session, uuid.uuid4().bytes, uuid.uuid4().bytes, d.out, d.into, d.update, d.watchdog, c.station, c.mac)

            def call(there, port, payload):
                a, b = (c, d) if there else (d, c)
                return pn.udp(b.mac, a.mac, b.ip, a.ip, *port, self.count, payload)
            ask, answer = (pn.RPC_PORT, 49152), (49152, pn.RPC_PORT)
            for key, there, pause, make in (
                    ("set_ip", True, 2, lambda: pn.dcp_set_ip(d.mac, c.mac, d.ip, xid + 1)),
                    ("set_done", False, 1, lambda: pn.dcp_set_done(c.mac, d.mac, xid + 1)),
                    ("arp", True, 2, lambda: pn.arp(d.mac, c.mac, True, c.ip, d.ip)),
                    ("arp_reply", False, 0.3, lambda: pn.arp(c.mac, d.mac, False, d.ip, c.ip)),
                    ("connect", True, 1, lambda: call(True, ask, rel.connect())),
                    ("connected", False, 3, lambda: call(False, answer, rel.connected(d.mac))),
                    ("prm_end", True, 1, lambda: call(True, ask, rel.control(0x0110, 1))),
                    ("prm_done", False, 1, lambda: call(False, answer, rel.control(0x0110, 8, True))),
                    ("ready", False, 4, lambda: call(False, ask, rel.control(0x0112, 2))),
                    ("ready_done", True, 1, lambda: call(True, answer, rel.control(0x0112, 8, True)))):
                yield pause
                if not there and not d.reachable:
                    break
                self.send(c if there else d, d if there else c, key, make())
                given = d.ip if key == "set_done" else given
            else:
                yield 1
                yield from self._exchange(d)
            d.silence()
            d.last.clear()
            yield 1000

    def _exchange(self, d):
        c, limit, half = self.controller, d.update * d.watchdog, d.update / 2
        d.state = "data"
        before = (d.out.area.signals, d.into.area.signals)
        heard = self.t                               # when the controller last received something
        while True:
            if d.present() != d.programs:            # another program was loaded, or a PLC is gone
                try:
                    d.check()
                    fits = (d.out.area.signals, d.into.area.signals) == before
                except NetworkError:
                    fits = False
                if not fits or None in d.programs:
                    return
            frame = d.out.build(d.mac, c.mac, d.take(c, d.spec["out"]), c.runs, self.t)
            self.send(c, d, "out", frame, d.out)
            if d.reachable:
                values, good = d.out.read(frame)
                d.give(d, values, d.spec["alive"], good)
            yield half
            if d.present() != d.programs:
                continue
            if d.reachable and c.plc is not None:
                frame = d.into.build(c.mac, d.mac, d.take(d, d.spec["into"]), d.runs, self.t)
                self.send(d, c, "into", frame, d.into)
                values, good = d.into.read(frame)
                d.give(c, values, d.spec["online"], good)
                d.online, heard = good, self.t
            yield half
            if self.t - heard >= limit:
                self.send(c, d, "abort", pn.abort(d.mac, c.mac))
                return

    # -- the wire ----------------------------------------------------------------------
    def send(self, a, b, key, frame, layout=None):
        self.count += 1
        news, before = True, None                    # before: the last telegram with other values
        if layout is not None:                       # cyclic: is anything different from the one before?
            device, content = (b if layout.is_out else a), (frame[20:-4], frame[-2])
            before, last = device.last.get(key, (None, None))
            news = last != content
            device.last[key] = (frame, content)
        (self.news if news else self.steady).append((self.count, self.t, frame, key, a, b, layout, before if news else None))

    def telegrams(self, since, what, limit):
        """The newest telegrams after number since. what: all, news (without repetitions) or setup (without cyclic data)"""
        with self.lock:
            found = []
            for store in (self.news, self.steady) if what == "all" else (self.news,):
                n = 0
                for rec in reversed(store):
                    if rec[0] <= since or n >= limit:
                        break
                    if what == "setup" and rec[6] is not None:
                        continue
                    found.append(rec)
                    n += 1
            found.sort(key=lambda rec: rec[0])
            rows = []
            for no, t, frame, key, a, b, layout, before in found[-limit:]:
                _, protocol, info = self._explain(frame, layout, before)
                everybody = key == "identify" or key == "arp"
                rows.append([no, round(t, 3), a.name, "all" if everybody else b.name, protocol, len(frame), info,
                             "cyclic" if layout else "alarm" if key == "abort" else "setup"])
            return dict(rows=rows, last=self.count, state=self.state())

    def _explain(self, frame, layout, before):
        """As profinet.explain. If values have changed, the text names them instead of the cycle number."""
        texts = self._texts(frame, layout)
        fields, protocol, info = pn.explain(frame, layout, texts)
        if before:
            changes = [f"{signal[0]} = {new}" for signal, old, new in zip(layout.area.signals, self._texts(before, layout), texts) if old != new]
            if frame[-2] != before[-2]:
                changes.insert(0, "PLC in RUN" if frame[-2] == pn.RUNNING else "PLC in STOP")
            info = ", ".join(changes) or info
        return fields, protocol, info

    def _texts(self, frame, layout):
        if layout is None:
            return []
        data = frame[20 + layout.data_at:] if layout.area.size else b""
        values = layout.area.unpack(data) if layout.area.size else []
        enums = {k: v for p in list(self.plcs.values()) if p.plc for k, v in p.plc.enums.items()}
        return [fmt_value(v, ts, enums) for v, (_, _, ts) in zip(values, layout.area.signals)]

    def telegram(self, number):
        with self.lock:
            rec = next((r for store in (self.news, self.steady) for r in store if r[0] == number), None)
            if rec is None:
                raise NetworkError(["This telegram is no longer stored"])
            no, t, frame, key, a, b, layout, before = rec
            fields, protocol, info = self._explain(frame, layout, before)
            about = ABOUT[key]
            if key in STEPS:
                about = f"Step {STEPS.index(key) + 1} of {len(STEPS)} of the start. {about}"
            return dict(no=no, time=t, hex=frame.hex(), fields=fields, protocol=protocol, info=info, about=about)

    def pcap(self):
        """All stored telegrams as a file for Wireshark, base64"""
        with self.lock:
            out = [struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)]
            for _, t, frame, *_ in sorted([*self.news, *self.steady], key=lambda r: r[0]):
                fraction, whole = math.modf(self.started + t / 1000)
                out.append(struct.pack("<IIII", int(whole), int(fraction * 1e6), len(frame), len(frame)) + frame)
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
            def card(s):
                return dict(name=s.name, station=s.station, ip=pn.ip_text(s.ip), mac=pn.mac_text(s.mac), plc=s.plc.state if s.plc else "")
            devices = []
            for d in self.devices:
                signals = []
                for (sender, receiver, lines), layout in zip(d.lines(), (d.out, d.into)):
                    for k, (source, goal, _) in enumerate(lines):
                        value, kind, place = "", "", ""
                        if layout is not None:
                            ts, (at, bit) = layout.area.signals[k][2], layout.area.places[k]
                            kind, place = ts.split(":")[-1], f"{layout.data_at + at}" + (f".{bit}" if bit is not None else "")
                            try:
                                value = receiver.plc.plc.fmt(goal) if receiver.plc else ""
                            except Exception:        # the new program does not have it any more
                                value = "?"
                        signals.append([f"{sender.name}.{source}", f"{receiver.name}.{goal}", kind, value, place])
                devices.append(dict(card(d), state=d.state, text=d.text, plugged=d.plugged, online=d.online, update=d.update,
                                    watchdog=d.update * d.watchdog, signals=signals))
            return dict(name=self.name, protocol=self.spec["protocol"], controller=card(self.controller), devices=devices, time=self.t, count=self.count)


def digest(spec):
    """Two networks with the same digest work the same. Line numbers do not matter."""
    plain = dict(spec, devices=[{k: ([s[:-1] for s in v] if isinstance(v, list) else v) for k, v in d.items() if k != "line"} for d in spec["devices"]])
    return json.dumps(plain, sort_keys=True)

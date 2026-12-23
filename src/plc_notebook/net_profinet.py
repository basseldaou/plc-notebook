"""A simulated PROFINET network: how the controller finds its devices, connects and exchanges data."""
import re
import uuid

from . import profinet as pn
from .network import Device, Network, NetworkError, Station
from .wire import ip_text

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



def _address(station, number):
    station.mac = bytes([2, 0, 0, 0, 0, number])     # 02: an address given by software, no manufacturer has it
    station.ip = bytes([192, 168, 0, number])
    station.station = re.sub(r"[^a-z0-9]+", "-", station.name.lower()).strip("-") or "plc"      # PROFINET allows only these characters
    station.where = f"{station.station}  {ip_text(station.ip)}"


class ProfinetDevice(Device):
    def __init__(self, network, spec, number):
        super().__init__(network, spec, number)
        _address(self, 2 + number)
        self.detail = f"every {self.update} ms, watchdog {self.update * self.watchdog} ms"

    def lay_out(self, out, into):
        self.out, self.into = (pn.Cyclic(out, into, is_out, 0x8000 + self.number) for is_out in (True, False))

    def place(self, is_out, k):
        layout = self.out if is_out else self.into
        at, bit = layout.area.places[k]
        return f"byte {layout.data_at + at}" + (f".{bit}" if bit is not None else "")

    def silence(self):
        """No connection: both sides work with 0."""
        self.quiet(True)
        self.quiet(False)


class ProfinetNetwork(Network):
    title, roles, find, shape = "PROFINET", ("Controller", "Device"), "DCP", "star"
    max_bytes = pn.MAX_DATA - 4

    def __init__(self, *args):
        self.session = 0
        super().__init__(*args)

    def make_stations(self):
        self.controller = Station(self, self.spec["controller"])
        _address(self.controller, 1)
        self.devices = [ProfinetDevice(self, d, i) for i, d in enumerate(self.spec["devices"])]

    def explain(self, rec):
        about = ABOUT[rec.key]
        if rec.key in STEPS:
            about = f"Step {STEPS.index(rec.key) + 1} of {len(STEPS)} of the start. {about}"
        return pn.explain(rec.frame, rec.layout, self._texts(rec.frame, rec.layout))[0], *self.summary(rec), about

    def summary(self, rec):
        """If values have changed, the text names them instead of the cycle number."""
        layout, frame = rec.layout, rec.frame
        if layout is None:
            return pn.explain(frame)[1:]
        if rec.before:
            before = rec.before[0]
            changes = [f"{signal[0]} = {new}" for signal, old, new in
                       zip(layout.area.signals, self._texts(before, layout), self._texts(frame, layout)) if old != new]
            if frame[-2] != before[-2]:
                changes.insert(0, "PLC in RUN" if frame[-2] == pn.RUNNING else "PLC in STOP")
            if changes:
                return "PNIO", ", ".join(changes)
        return "PNIO", pn.cyclic_text(frame)

    def _texts(self, frame, layout):
        if layout is None or not layout.area.size:
            return []
        return [self.text_of(v, ts) for v, (_, _, ts) in zip(layout.area.unpack(frame[20 + layout.data_at:]), layout.area.signals)]

    def send(self, a, b, key, frame, layout=None):
        """layout: only for cyclic telegrams"""
        self.record(frame, key, a.name, "all" if key in ("identify", "arp") else b.name,
                    "cyclic" if layout else "alarm" if key == "abort" else "setup", layout,
                    layout and ((b if layout.is_out else a).last, (frame[20:-4], frame[-2])))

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

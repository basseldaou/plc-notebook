import asyncio
import base64
import struct
import time
import unittest

import helpers  # noqa: F401
from plc_notebook import profinet as pn
from plc_notebook.project import CellError, Project, split_cell
from plc_notebook.runtime import Runtime, RuntimeFault
from plc_notebook.wire import Area, arp, checksum

FILLER = """TYPE E_Mode : (Idle, Busy); END_TYPE
PROGRAM P VAR Go : BOOL := TRUE; Speed : REAL := 12.5; Pause : TIME := T#1s5ms; Mode : E_Mode := E_Mode.Busy; List : ARRAY[0..2] OF INT;
Done, On : BOOL; N : DINT; END_VAR VAR CONSTANT Fixed : BOOL := TRUE; END_VAR END_PROGRAM"""
CAPPER = """TYPE E_Mode : (Idle, Busy); END_TYPE
PROGRAM P VAR Go, On : BOOL; Speed : REAL; Pause : TIME; Mode : E_Mode; Whole : INT; Done : BOOL := TRUE; N : DINT := -7; END_VAR END_PROGRAM"""
LINES = """Filler.Go => Capper.Go; Filler.Speed => Capper.Speed; Filler.Pause => Capper.Pause; Filler.Mode => Capper.Mode;
Capper.Done => Filler.Done; Capper.N => Filler.N; ONLINE => Filler.On; ONLINE => Capper.On;"""


def network(lines=LINES, options="(UPDATE := T#8ms)", name="Line"):
    return f"NETWORK {name} : PROFINET\nCONTROLLER Filler;\nDEVICE Capper {options}\n{lines}\nEND_DEVICE\nEND_NETWORK"


def spec(*args, **kw):
    return split_cell(network(*args, **kw))[0][0].network


class Language(unittest.TestCase):
    def test_directions_and_options(self):
        net = spec("Filler.a => Capper.b[1]; Capper.c.Q => Filler.d; online => filler.e;", "(UPDATE := T#32ms, WATCHDOG := 5)")
        d = net["devices"][0]
        self.assertEqual((net["controller"], d["name"], d["update"], d["watchdog"]), ("Filler", "Capper", 32, 5))
        self.assertEqual([s[:2] for s in d["out"]], [["a", "b[1]"]])
        self.assertEqual([s[:2] for s in d["into"]], [["c.Q", "d"]])
        self.assertEqual([s[0] for s in d["online"]], ["e"])

    def test_a_network_is_not_part_of_the_program(self):
        project = Project("T")
        project.update(split_cell("PROGRAM P\nEND_PROGRAM\n" + network())[0], "a", "In [1]")
        self.assertEqual(len(project.networks), 1)
        self.assertNotIn("NETWORK", project.assemble()[0])

    def test_messages(self):
        for text, part in ((network(options="(UPDATE := T#10ms)"), "UPDATE is one of"), (network(options="(WATCHDOG := 1)"), "2 to 255"),
                           (network("Filler.a => Filler.b;"), "Both signals are in Filler"), (network("a => Capper.b;"), "Write the PLC in front"),
                           (network("Filler.a => Capper.b; Filler.c => capper.B;"), "already gets a value"), (network(""), "exchanges no signals"),
                           (network().replace("PROFINET", "BACNET"), "Unknown protocol"), (network().replace("CONTROLLER Filler;", ""), "CONTROLLER"),
                           (network().replace("END_DEVICE", ""), "DEVICE"), (network().replace("Capper", "Filler"), "already in this network")):
            with self.subTest(part), self.assertRaises(CellError) as e:
                split_cell(text)
            self.assertIn(part, str(e.exception))


class Telegrams(unittest.TestCase):
    """Building and explaining share no code, so each checks the other."""

    def setUp(self):
        types = ["BOOL", "BOOL", "INT", "REAL", "LREAL", "TIME", "BOOL", "ENUM:E", "UDINT"]
        self.values = [True, False, -2, 1.5, -0.1, -1005, True, 3, 4_000_000_000]
        self.area = Area([(f"A.s{i}", f"B.s{i}", t) for i, t in enumerate(types)])
        self.back = Area([("B.x", "A.x", "BOOL")])
        self.a, self.b = bytes([2, 0, 0, 0, 0, 1]), bytes([2, 0, 0, 0, 0, 2])

    def flat(self, fields):
        for f in fields:
            yield f
            yield from self.flat(f["sub"])

    def test_values_travel_unchanged(self):
        self.assertEqual(self.area.size, 1 + 2 + 4 + 8 + 4 + 1 + 2 + 4)
        self.assertEqual(self.area.unpack(self.area.pack(self.values)), self.values)
        out = pn.Cyclic(self.area, self.back, True, 0x8000)
        frame = out.build(self.b, self.a, self.values, True, 10)
        self.assertEqual(out.read(frame), (self.values, True))
        self.assertEqual((len(frame), frame[12:20].hex(), frame[-4:].hex()), (64, "8100c00088928000", "01403500"))
        self.assertEqual(out.read(out.build(self.b, self.a, self.values, False, 10)), (self.area.zeros(), False))

    def test_an_empty_direction(self):
        none = Area([])
        for is_out in (True, False):
            layout = pn.Cyclic(self.area, none, is_out, 0x8000)
            values = self.values if is_out else []
            self.assertEqual(layout.read(layout.build(self.b, self.a, values, True, 0)), (values, True))

    def test_every_byte_is_explained(self):
        out, into = pn.Cyclic(self.area, self.back, True, 0x8001), pn.Cyclic(self.area, self.back, False, 0x8001)
        rel = pn.Relation(1, bytes(16), bytes(range(16)), out, into, 16, 3, "filler", self.a)
        ip = bytes([192, 168, 0, 1])

        def udp(payload):
            return pn.udp(self.b, self.a, ip, ip, 0x8894, 49152, 1, payload)
        cases = {"Identify request": pn.dcp_identify(self.a, "capper", 1), "Identify response": pn.dcp_identified(self.a, self.b, "capper", bytes(4), 1),
                 "Set request": pn.dcp_set_ip(self.b, self.a, ip, 2), "Set response, OK": pn.dcp_set_done(self.a, self.b, 2),
                 "Who has": arp(self.b, self.a, True, ip, ip), "is at": arp(self.b, self.a, False, ip, ip),
                 "Connect request": udp(rel.connect()), "Connect response": udp(rel.connected(self.b)),
                 "Control request, end of parameters": udp(rel.control(0x0110, 1)), "Control response, application ready": udp(rel.control(0x0112, 8, True)),
                 "watchdog expired": pn.abort(self.b, self.a), "RTC1": out.build(self.b, self.a, self.values, True, 5)}
        for text, frame in cases.items():
            with self.subTest(text):
                fields, _, info = pn.explain(frame, out if text == "RTC1" else None, [str(v) for v in self.values])
                self.assertIn(text, info)
                every = list(self.flat(fields))
                self.assertFalse([f for f in every if f["n"].startswith("Block 0x") or f["n"] == "Content" or "unknown" in f["v"]])
                covered = {k for f in every if not f["sub"] for k in range(*f["at"])}
                self.assertEqual(covered, set(range(len(frame))))

    def test_checksums(self):
        frame = pn.udp(self.b, self.a, bytes(4), bytes(4), 1, 2, 3, b"hello")
        self.assertEqual(checksum(frame[14:34]), 0)
        self.assertEqual(checksum(frame[26:34] + struct.pack(">HH", 17, 13) + frame[34:47]), 0)

    def test_a_broken_telegram_is_no_error(self):
        frame = pn.dcp_identify(self.a, "capper", 1)
        for n in range(len(frame)):
            pn.explain(frame[:n])


class Runs(unittest.TestCase):
    def setUp(self):
        self.rt = Runtime()
        self.addCleanup(self.close)

    def close(self):
        for net in self.rt.networks.values():
            net.close()
        for name in list(self.rt.plcs):
            self.ask("control", name=name, action="stop")

    def ask(self, op, owner="a", **args):
        return self.rt.handle(dict(args, op=op), owner)

    def load(self, name, source, owner="a"):
        self.ask("download", owner, name=name, source=source, origins=[], cycle_ms=5, program="P")

    def values(self, plc, *paths):
        return [r[1] for r in self.ask("values", name=plc, paths=list(paths))["rows"]]


class Exchange(Runs):
    def both(self, *args, **kw):
        self.load("Filler", FILLER)
        self.load("Capper", CAPPER, "b")
        self.ask("networks", networks=[spec(*args, **kw)])

    def device(self):
        return self.ask("network", name="Line")["devices"][0]

    def until(self, check, what, seconds=6):
        end = time.time() + seconds
        while not check():
            self.assertLess(time.time(), end, f"{what}: {self.device()}")
            time.sleep(0.02)

    def connected(self):
        self.until(lambda: self.device()["online"], "connected")

    def test_signals_arrive(self):
        self.both()
        self.connected()
        self.until(lambda: self.values("Capper", "On") == [True], "ONLINE")
        self.assertEqual(self.values("Capper", "Go", "Speed", "Pause", "Mode"), [True, 12.5, 1005, 1])
        self.assertEqual(self.values("Filler", "Done", "N", "On"), [True, -7, True])
        self.ask("write", name="Filler", items=[["Speed", "99.0"]])
        self.until(lambda: self.values("Capper", "Speed") == [99.0], "new value")
        rows = self.ask("telegrams", name="Line", since=0, what="news", limit=100)["rows"]
        self.assertEqual(rows[-1][6], "Filler.Speed = 99")          # the list names what has changed

    def test_waits_for_the_partner(self):
        self.load("Filler", FILLER)
        self.assertEqual(self.ask("networks", networks=[spec()])[0]["devices"][0]["plc"], "")
        self.until(lambda: self.device()["state"] == "search", "searching")
        self.load("Capper", CAPPER, "b")
        self.connected()

    def test_stop_gives_zero(self):
        self.both()
        self.connected()
        self.ask("control", name="Capper", action="stop")
        self.until(lambda: self.values("Filler", "Done", "N", "On") == [False, 0, False], "STOP")
        self.assertEqual(self.device()["state"], "data")            # still connected
        self.ask("control", name="Capper", action="run")
        self.until(lambda: self.values("Filler", "N", "On") == [-7, True], "RUN")

    def test_unplug_and_plug(self):
        self.both()
        self.connected()
        self.ask("plug", name="Line", device="Capper", on=False)
        self.until(lambda: self.values("Filler", "N", "On") + self.values("Capper", "Speed", "On") == [0, False, 0.0, False], "unplugged")
        rows = self.ask("telegrams", name="Line", since=0, what="setup", limit=100)["rows"]
        self.assertEqual([r[-1] for r in rows].count("alarm"), 1)
        self.ask("plug", name="Line", device="Capper", on=True)
        self.connected()

    def test_new_programs(self):
        self.both()
        self.connected()
        self.load("Capper", CAPPER.replace("-7", "-8"), "b")
        self.until(lambda: self.values("Filler", "N") == [-8], "same signals")
        self.load("Capper", CAPPER.replace("N : DINT", "N : INT"), "b")
        self.until(lambda: self.device()["state"] == "error", "wrong type")
        self.assertIn("Capper.N is INT, but Filler.N is DINT", self.device()["text"])
        self.assertEqual(self.values("Filler", "N", "On"), [0, False])

    def test_faults_in_the_signals(self):
        self.load("Filler", FILLER)
        self.load("Capper", CAPPER, "b")
        for line, part in (("Filler.Speed => Capper.Whole;", "Both must have the same type"), ("Filler.Nix => Capper.Go;", "Nix"),
                           ("Filler.List => Capper.Whole;", "cannot be sent"), ("Capper.Done => Filler.Fixed;", "CONSTANT"),
                           ("Filler.Go => Capper.Go; ONLINE => Filler.N;", "must be a BOOL")):
            with self.subTest(part), self.assertRaises(RuntimeFault) as e:
                self.ask("networks", networks=[spec(line)])
            self.assertIn(part, str(e.exception))
        self.assertEqual(self.rt.networks, {})

    def test_owner_and_removal(self):
        self.both()
        self.rt.clients = {1: "a", 2: "b"}
        first = self.rt.networks["LINE"]
        self.ask("networks", networks=[spec()])
        self.assertIs(self.rt.networks["LINE"], first)              # unchanged: the connection stays
        with self.assertRaisesRegex(RuntimeFault, "another open notebook"):
            self.ask("networks", "b", networks=[spec("Filler.Go => Capper.Go;")])
        self.ask("networks", networks=[])
        self.assertTrue(first.closed)
        with self.assertRaisesRegex(RuntimeFault, "No network named"):
            self.ask("network", name="Line")

    def test_list_and_file(self):
        self.both()
        self.connected()
        time.sleep(0.2)
        ask = lambda what: self.ask("telegrams", name="Line", since=0, what=what, limit=400)["rows"]      # noqa: E731
        setup, news, every = ask("setup"), ask("news"), ask("all")
        self.assertEqual([r[4] for r in setup[-12:]], ["PN-DCP"] * 4 + ["ARP"] * 2 + ["PNIO-CM"] * 6)
        self.assertLess(len(news), len(every))
        self.assertEqual([r[0] for r in every], list(range(1, len(every) + 1)))
        t = self.ask("telegram", name="Line", number=news[-1][0])
        self.assertIn("PNIO", t["protocol"])
        self.assertTrue(t["about"])
        data = base64.b64decode(self.ask("pcap", name="Line"))
        self.assertEqual(struct.unpack_from("<IHH", data), (0xA1B2C3D4, 2, 4))
        at, n = 24, 0
        while at < len(data):
            at += 16 + struct.unpack_from("<I", data, at + 8)[0]
            n += 1
        self.assertEqual(at, len(data))
        self.assertGreaterEqual(n, len(every))


class Viewer(unittest.IsolatedAsyncioTestCase):
    async def test_messages(self):
        from plc_notebook.capture import Capture
        rt = Runtime()

        class Client:
            def call(self, op, **args):
                return rt.handle(dict(args, op=op), "a")
        with self.assertRaises(RuntimeFault):
            Capture(Client(), "Nix")
        Client().call("networks", networks=[spec()])
        self.addCleanup(rt.networks["LINE"].close)
        viewer, sent = Capture(Client(), "line"), []
        viewer.send = sent.append
        viewer.start()
        self.addCleanup(viewer.close)
        self.assertEqual(viewer.network, "Line")
        await asyncio.sleep(0.3)
        data = [m for m in sent if m["type"] == "data"]
        self.assertTrue(data[0]["again"])
        self.assertEqual([m["again"] for m in data[1:]], [False] * (len(data) - 1))
        viewer._on_message(None, {"type": "what", "what": "all"}, [])
        viewer._on_message(None, {"type": "pause", "on": True}, [])
        await asyncio.sleep(0.3)
        last = [m for m in sent if m["type"] == "data"][-1]
        self.assertEqual((last["what"], last["paused"], last["rows"]), ("all", True, []))
        viewer._on_message(None, {"type": "save", "view": "v"}, [])
        viewer._on_message(None, {"type": "select", "number": 9999, "view": "v"}, [])
        viewer._on_message(None, {"type": "plug"}, [])                 # incomplete: ignored
        self.assertEqual([m["type"] for m in sent if m["type"] != "data"], ["file", "error"])


if __name__ == "__main__":
    unittest.main()

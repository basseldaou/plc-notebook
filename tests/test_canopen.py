import base64
import struct
import time
import unittest

import helpers  # noqa: F401
from plc_notebook import canopen as co
from plc_notebook.project import CellError, split_cell
from plc_notebook.runtime import RuntimeFault
from test_network import Runs

MANAGER = "PROGRAM P VAR Go : BOOL := TRUE; Speed : REAL := 12.5; Big : LREAL := 3.0; A1, A2 : REAL; On1, On2 : BOOL; END_VAR END_PROGRAM"
DRIVE = "PROGRAM P VAR Go, On : BOOL; Speed, Act : REAL; Big : LREAL; END_VAR Act := Speed + 1.0; END_PROGRAM"
HEAD = "Station (BITRATE := 500, CYCLE := T#20ms, HEARTBEAT := T#50ms)"


def node(n, options=""):
    return (f"NODE D{n} {options}\nStation.Go => D{n}.Go; Station.Speed => D{n}.Speed; Station.Big => D{n}.Big; D{n}.Act => Station.A{n};\n"
            f"ONLINE => Station.On{n}; ONLINE => D{n}.On;\nEND_NODE\n")


def network(nodes=None, head=HEAD):
    return f"NETWORK Water : CANOPEN\nMANAGER {head};\n{node(1) + node(2) if nodes is None else nodes}END_NETWORK"


def spec(*args, **kw):
    return split_cell(network(*args, **kw))[0][0].network


def flat(fields):
    for f in fields:
        yield f
        yield from flat(f["sub"])


class Language(unittest.TestCase):
    def test_options(self):
        net = spec()
        self.assertEqual([net[k] for k in ("bitrate", "cycle", "heartbeat")], [500, 20, 50])
        self.assertEqual([d["id"] for d in net["devices"]], [2, 3])
        net = spec(node(1, "(ID := 3)") + node(2), "Station")
        self.assertEqual([net[k] for k in ("bitrate", "cycle", "heartbeat")], [250, 50, 200])
        self.assertEqual([d["id"] for d in net["devices"]], [3, 2])

    def test_messages(self):
        for text, part in ((network(head="Station (BITRATE := 300)"), "BITRATE is one of 50, 125"), (network(head="Station (CYCLE := T#1ms)"), "CYCLE is a time from T#5ms"),
                           (network(head="Station (HEARTBEAT := 5)"), "HEARTBEAT is a time"), (network(head="Station (UPDATE := T#5ms)"), "MANAGER has no option UPDATE"),
                           (network(node(1, "(ID := 1)")), "The manager has number 1"), (network(node(1, "(ID := 7)") + node(2, "(ID := 7)")), "D1 already has the ID 7"),
                           (network(node(1, "(WATCHDOG := 3)")), "NODE has no option"), (network("SLAVE D1 END_SLAVE\n"), "holds MANAGER and NODE"),
                           (network(""), "needs a NODE"), (network().replace("END_NODE\nEND", "END"), "no END_NODE")):
            with self.subTest(part), self.assertRaises(CellError) as e:
                split_cell(text)
            self.assertIn(part, str(e.exception))


class Telegrams(unittest.TestCase):
    def test_on_the_cable(self):
        self.assertEqual(co.checksum([int(b) for c in b"123456789" for b in f"{c:08b}"]), 0x059E)       # check value of CRC-15/CAN
        crc, stuffed, bits = co.wire(co.build(0))
        self.assertEqual((crc, bits), (0, 47 + stuffed))
        self.assertEqual(stuffed, 6)                 # 34 zeros: one bit after every 5
        for data in (bytes(8), b"\xff" * 8, b"\x0f\x83" * 4):
            self.assertLessEqual(co.wire(co.build(0x7FF, data))[2], co.longest(8))

    def test_signals_fill_telegrams_of_8_bytes(self):
        found = co.pdos(True, 5, [("a", "b", ts) for ts in ("BOOL", "BOOL", "REAL", "LREAL", "INT", "BOOL")])
        self.assertEqual([(p.name, p.cob, p.first, p.area.size) for p in found], [("RPDO 1", 0x205, 0, 5), ("RPDO 2", 0x305, 2 + 1, 8), ("RPDO 3", 0x405, 4, 3)])
        self.assertEqual([o & 0xFF for p in found for o in p.objects], [8, 32, 64, 16, 8])
        self.assertEqual([o >> 8 & 0xFF for p in found for o in p.objects], [1, 2, 3, 4, 5])

    def test_settings(self):
        book = co.Dictionary(5)
        reason = lambda answer: (answer[0], int.from_bytes(answer[4:], "little"))      # noqa: E731
        self.assertEqual(book.answer(co.write_order(0x1017, 0, 2, 200)), bytes.fromhex("6017100000000000"))
        self.assertEqual(book.answer(co.read_order(0x1017, 0)), bytes.fromhex("4b171000c8000000"))
        self.assertEqual(reason(book.answer(co.read_order(0x5000, 0))), (0x80, 0x06020000))
        self.assertEqual(reason(book.answer(co.write_order(0x1000, 0, 4, 1))), (0x80, 0x06010002))
        self.assertEqual(reason(book.answer(co.write_order(0x1017, 0, 4, 1))), (0x80, 0x06070010))
        self.assertEqual(reason(book.answer(bytes(8))), (0x80, 0x05040001))
        p, = co.pdos(True, 5, [("a", "b", "REAL")])
        self.assertIsNone(book.pdo(True, 0x205))
        for entry in p.setup():
            self.assertEqual(book.answer(co.write_order(*entry))[0], 0x60)
        self.assertEqual((book.pdo(True, 0x205), book.pdo(False)), (0, []))

    def test_every_byte_is_explained(self):
        pdo, = co.pdos(False, 2, [("D.a", "M.a", "BOOL"), ("D.b", "M.b", "REAL")])
        frames = [co.build(0, b"\x01\x02"), co.build(0x80), co.build(0x82, b"\x30\x81\x11" + bytes(5)), co.build(0x702, b"\0"), co.build(0x702, b"\x7f"),
                  co.build(0x182, pdo.area.pack([True, 1.5])), co.build(co.NO_ACK, bytes(8)), co.build(0x123, b"abc")]
        orders = [co.read_order(0x1018, 1), co.write_order(0x1016, 1, 4, 0x10190), co.write_order(0x1000, 0, 4, 1), *(co.write_order(*e) for e in pdo.setup())]
        book = co.Dictionary(2)
        for o in orders:
            frames += [co.build(0x602, o), co.build(0x582, book.answer(o))]
        for frame in frames:
            with self.subTest(frame.hex()):
                every = list(flat(co.explain(frame, pdo if frame[3] == 0x82 and frame[2] == 1 else None, (0x203,), 250, {1: "M", 2: "D"})))
                self.assertFalse([f for f in every if "unknown" in f["v"] or f["n"] == "Broken telegram"])
                self.assertEqual({k for f in every if not f["sub"] for k in range(*f["at"])}, set(range(len(frame))))
                self.assertNotIn("unknown", co.say(frame, {}))
                for n in range(len(frame)):
                    co.explain(frame[:n])            # broken telegrams are no error
        self.assertIn("won against 0x203", str(co.explain(frames[0], None, (0x203,))))


class Exchange(Runs):
    def start(self, *names):
        for name in names:
            self.load(name, MANAGER if name == "Station" else DRIVE, name)
        self.ask("networks", networks=[spec()])

    def devices(self):
        return self.ask("network", name="Water")["devices"]

    def online(self):
        return [d["online"] for d in self.devices()]

    def until(self, check, what, seconds=8):
        end = time.time() + seconds
        while not check():
            self.assertLess(time.time(), end, f"{what}: {self.devices()}")
            time.sleep(0.01)

    def running(self):
        self.start("Station", "D1", "D2")
        self.until(lambda: self.online() == [True, True], "online")

    def rows(self, what="setup"):
        return self.ask("telegrams", name="Water", since=0, what=what, limit=1000)["rows"]

    def test_signals_arrive(self):
        self.running()
        self.until(lambda: self.values("Station", "A1", "A2") == [13.5, 13.5], "both answers")
        self.assertEqual(self.values("D2", "Go", "Speed", "Big", "On"), [True, 12.5, 3.0, True])
        self.ask("write", name="Station", items=[["Speed", "20.0"]])
        self.until(lambda: self.values("Station", "A1", "A2") == [21.0, 21.0], "new value")
        news = [r[6] for r in self.rows("news")]
        self.assertIn("Station.Speed = 20", news)
        self.assertIn("D1.Act = 21", news)
        self.assertFalse([r for r in self.rows() if r[-1] == "alarm"])
        self.assertEqual(max(r[5] for r in self.rows("all")), 8)
        for r in self.rows("all")[-20:]:
            self.assertTrue(self.ask("telegram", name="Water", number=r[0])["about"])

    def test_the_lowest_identifier_goes_first(self):
        self.running()
        time.sleep(0.2)
        rows = self.rows("all")
        k = next(k for k in range(len(rows) - 9, 0, -1) if rows[k][4] == "SYNC")
        seen = [int(self.ask("telegram", name="Water", number=r[0])["hex"][:8], 16) for r in rows[k:k + 7]]
        self.assertEqual([i for i in seen if i < 0x700], [0x80, 0x182, 0x183, 0x202, 0x203, 0x302, 0x303][:len([i for i in seen if i < 0x700])])
        times = [r[1] for r in rows]
        self.assertEqual(times, sorted(times))

    def test_only_the_unplugged_node_is_lost(self):
        self.running()
        self.ask("plug", name="Water", device="D1", on=False)
        self.until(lambda: self.values("Station", "A1", "On1") == [0.0, False], "the manager notices it")
        self.until(lambda: self.values("D1", "Speed", "On") == [0.0, False], "the node notices it")
        self.assertEqual(self.online(), [False, True])
        self.assertEqual(self.values("Station", "A2"), [13.5])
        self.assertIn("No heartbeat of node 2 (D1) for 100 ms", next(r[6] for r in self.rows() if r[-1] == "alarm"))
        self.ask("plug", name="Water", device="D1", on=True)
        self.until(lambda: self.online() == [True, True], "again")

    def test_nobody_confirms(self):
        self.running()
        for d in ("D1", "D2"):
            self.ask("plug", name="Water", device=d, on=False)
        self.until(lambda: self.online() == [False, False], "both lost")
        self.assertEqual(len([r for r in self.rows() if "Nobody has confirmed" in r[6]]), 1)

    def test_order_of_start_does_not_matter(self):
        self.start("D1", "D2")
        self.assertEqual(self.devices()[0]["state"], "wait")
        self.load("Station", MANAGER, "Station")
        self.until(lambda: self.online() == [True, True], "online")

    def test_a_node_that_comes_later(self):
        self.start("Station", "D1")
        self.until(lambda: self.online() == [True, False], "first node")
        self.load("D2", DRIVE, "D2")
        self.until(lambda: self.online() == [True, True], "second node")
        self.assertFalse([d for d in self.devices() if "Internal" in d["text"]])

    def test_stop(self):
        self.running()
        self.ask("control", name="D1", action="stop")
        self.until(lambda: self.values("Station", "A1", "On1", "On2") == [0.0, False, True], "node in STOP")
        self.assertIn("0x6200", next(r[6] for r in self.rows() if r[-1] == "alarm"))
        self.ask("control", name="D1", action="run")
        self.until(lambda: self.online() == [True, True], "node in RUN")
        self.ask("control", name="Station", action="stop")
        self.until(lambda: self.values("D2", "Go", "Speed", "On") == [False, 0.0, False], "manager in STOP")
        self.assertTrue(self.devices()[1]["detail"].startswith("PRE-OPERATIONAL"))
        self.ask("control", name="Station", action="run")
        self.until(lambda: self.online() == [True, True], "manager in RUN")

    def test_new_programs(self):
        self.running()
        self.load("D1", DRIVE.replace("1.0", "2.0"), "D1")
        self.until(lambda: self.values("Station", "A1") == [14.5], "same signals")
        self.load("D1", DRIVE.replace("Speed, Act : REAL", "Speed : REAL; Act : LREAL"), "D1")
        self.until(lambda: self.devices()[0]["state"] == "error", "wrong type")
        self.until(lambda: self.values("Station", "A1", "On1", "On2") + self.values("D1", "Speed", "On") == [0.0, False, True, 0.0, False], "no old values")

    def test_limits(self):
        self.load("Station", "PROGRAM P VAR a : ARRAY[1..5] OF LREAL; END_VAR END_PROGRAM", "a")
        self.load("D1", "PROGRAM P VAR a : ARRAY[1..5] OF LREAL; END_VAR END_PROGRAM", "b")
        lines = lambda n: "NODE D1\n" + "".join(f"Station.a[{k}] => D1.a[{k}];" for k in range(1, n + 1)) + "\nEND_NODE\n"      # noqa: E731
        with self.assertRaisesRegex(RuntimeFault, "more than 32 bytes"):
            self.ask("networks", networks=[spec(lines(5))])
        with self.assertRaisesRegex(RuntimeFault, "bus is too slow"):
            self.ask("networks", networks=[spec(lines(4), "Station (BITRATE := 50, CYCLE := T#10ms)")])
        self.ask("networks", networks=[spec(lines(4), "Station (BITRATE := 50, CYCLE := T#20ms)")])

    def test_file_for_wireshark(self):
        self.running()
        data = base64.b64decode(self.ask("pcap", name="Water"))
        self.assertEqual(struct.unpack_from("<I", data, 20)[0], 227)     # SocketCAN
        size = struct.unpack_from("<I", data, 32)[0]
        self.assertEqual(size, 8 + data[40 + 4])


if __name__ == "__main__":
    unittest.main()

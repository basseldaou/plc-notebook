import base64
import struct
import time
import unittest

import helpers  # noqa: F401
from plc_notebook import modbus as mb
from plc_notebook.project import CellError, split_cell
from plc_notebook.runtime import RuntimeFault
from plc_notebook.wire import arp, checksum
from test_canopen import DRIVE, MANAGER, flat
from test_network import Runs

HEAD = "Station (CYCLE := T#50ms)"


class Host:
    def __init__(self, n):
        self.mac, self.ip = bytes([2, 0, 0, 0, 0, n]), bytes([192, 168, 0, n])


def server(n, options="(TIMEOUT := T#300ms)"):
    return (f"SERVER D{n} {options}\nStation.Go => D{n}.Go; Station.Speed => D{n}.Speed; Station.Big => D{n}.Big; D{n}.Act => Station.A{n};\n"
            f"ONLINE => Station.On{n}; ONLINE => D{n}.On;\nEND_SERVER\n")


def network(servers=None, head=HEAD):
    return f"NETWORK Water : MODBUS\nCLIENT {head};\n{server(1) + server(2) if servers is None else servers}END_NETWORK"


def spec(*args, **kw):
    return split_cell(network(*args, **kw))[0][0].network


class Language(unittest.TestCase):
    def test_options(self):
        net = spec()
        self.assertEqual((net["cycle"], [d["watchdog"] for d in net["devices"]]), (50, [300, 300]))
        net = spec(server(1, ""), "Station")
        self.assertEqual((net["cycle"], net["devices"][0]["watchdog"]), (100, 1000))
        self.assertEqual(spec(server(1, ""), "Station (CYCLE := T#2s)")["devices"][0]["watchdog"], 6000)

    def test_messages(self):
        for text, part in ((network(head="Station (CYCLE := T#1ms)"), "CYCLE is a time from T#10ms"), (network(head="Station (BITRATE := 125)"), "CLIENT has no option BITRATE"),
                           (network(server(1, "(ID := 1)")), "SERVER has no option ID"), (network(server(1, "(TIMEOUT := 5)")), "TIMEOUT is a time"),
                           (network(server(1, "(TIMEOUT := T#100ms)")), "longer than two cycles"), (network("NODE D1 END_NODE\n"), "holds CLIENT and SERVER"),
                           (network(""), "needs a SERVER"), (network().replace("END_SERVER\nEND", "END"), "no END_SERVER")):
            with self.subTest(part), self.assertRaises(CellError) as e:
                split_cell(text)
            self.assertIn(part, str(e.exception))


class Telegrams(unittest.TestCase):
    a, b = Host(1), Host(10)

    def test_tables(self):
        signals = [("a", "b", ts) for ts in ("REAL", "BOOL", "SINT", "LREAL", "BOOL", "DINT")]
        values = [1.5, True, -2, -3.25, False, -70000]
        bits, words = mb.Table("coils", signals), mb.Table("holding", signals)
        self.assertEqual((bits.pack(values), bits.unpack([1, 0])), ([1, 0], [True, False]))
        self.assertEqual(words.pack(values), [0x3FC0, 0, 0xFFFE, 0xC00A, 0, 0, 0, 0xFFFE, 0xEE90])
        self.assertEqual(words.unpack(words.pack(values)), [1.5, -2, -3.25, -70000])
        self.assertEqual([words.place(k) for k in range(4)], ["holding register 0 to 1", None, "holding register 2", "holding register 3 to 6"])
        self.assertEqual(bits.place(4), "coil 1")

    def test_answers_of_a_server(self):
        """The orders and answers are the examples of the Modbus specification, as far as it has them."""
        memory = mb.Memory(coils=40, inputs=20, registers=10, holding=120)
        memory.tables["holding"][107:110] = [0x022B, 0, 0x64]
        for order, answer in (("03 006b 0003", "03 06 022b 0000 0064"), ("0f 0013 000a 02 cd01", "0f 0013 000a"), ("01 0013 000a", "01 02 cd01"),
                              ("10 0001 0002 04 000a 0102", "10 0001 0002"), ("03 0001 0002", "03 04 000a 0102"), ("05 0001 ff00", "05 0001 ff00"),
                              ("06 0001 0003", "06 0001 0003"), ("02 0000 0014", "02 03 000000"), ("04 0009 0001", "04 02 0000"),
                              ("2b 0e", "ab 01"), ("04 0009 0002", "84 02"), ("03 0000 007e", "83 03"), ("01 0000 0000", "81 03"),
                              ("05 0001 1234", "85 03"), ("10 0001 0002 03 000a01", "90 03"), ("10 0077 0002 04 00000000", "90 02"), ("03", "83 03")):
            with self.subTest(order):
                self.assertEqual(memory.answer(bytes.fromhex(order)), bytes.fromhex(answer))

    def test_checksums(self):
        for payload in (b"", b"hello"):
            frame = mb.tcp(self.a, self.b, 50000, 502, 1, 2, mb.PSH | mb.ACK, payload, 3)
            n = 20 + len(payload)
            self.assertEqual(checksum(frame[14:34]), 0)
            self.assertEqual(checksum(frame[26:34] + struct.pack(">HH", 6, n) + frame[34:34 + n]), 0)
            self.assertEqual(mb.parse(frame), (50000, 502, 1, 2, mb.PSH | mb.ACK, payload))

    def test_every_byte_is_explained(self):
        table = mb.Table("registers", [("a", "b", "REAL"), ("c", "d", "INT")])
        memory = mb.Memory(coils=9, registers=3)
        orders = [mb.read_order(4, 3), mb.write_order(15, [1] * 9), mb.read_order(1, 9), mb.read_order(3, 1), bytes.fromhex("050001ff00")]
        frames = [mb.tcp(self.a, self.b, 50000, 502, 1, 2, f, b"", 3) for f in (mb.SYN, mb.ACK, mb.RST, mb.FIN | mb.ACK)]
        frames += [arp(self.b.mac, self.a.mac, asks, self.a.ip, self.b.ip) for asks in (True, False)]
        for o in orders:
            frames.append(mb.tcp(self.a, self.b, 50000, 502, 1, 2, 24, mb.wrap(1, 1, o), 3))
            frames.append(mb.tcp(self.b, self.a, 502, 50000, 1, 2, 24, mb.wrap(1, 1, memory.answer(o)), 3))
        for frame in frames:
            with self.subTest(frame.hex()):
                every = list(flat(mb.explain(frame, table)))
                self.assertFalse([f for f in every if f["n"] == "Broken telegram" or "unknown" in f["v"] and "address" not in f["v"]])
                self.assertEqual({k for f in every if not f["sub"] for k in range(*f["at"])}, set(range(len(frame))))
                self.assertTrue(mb.say(frame)[1])
                for n in range(len(frame)):
                    mb.explain(frame[:n], table)     # broken telegrams are no error
        self.assertEqual([f["n"] for f in mb.explain(frames[6], table) if not f.get("fold")], ["Modbus TCP", "Modbus"])
        self.assertEqual([f["n"] for f in mb.explain(frames[4], table) if not f.get("fold")][:2], ["Ethernet", "ARP"])
        self.assertEqual(mb.say(frames[6])[1], "Read input registers 0 to 2")
        self.assertIn("Refused, read holding registers: unknown address", [mb.say(f)[1] for f in frames])


class Exchange(Runs):
    def start(self, *names, net=None):
        for name in names:
            self.load(name, MANAGER if name == "Station" else DRIVE, name)
        self.ask("networks", networks=[net or spec()])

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

    def alarms(self):
        return [r[6] for r in self.rows() if r[-1] == "alarm"]

    def test_signals_arrive(self):
        self.running()
        self.until(lambda: self.values("Station", "A1", "A2") == [13.5, 13.5], "both answers")
        self.assertEqual(self.values("D2", "Go", "Speed", "Big", "On"), [True, 12.5, 3.0, True])
        self.ask("write", name="Station", items=[["Speed", "20.0"]])
        self.until(lambda: self.values("Station", "A1", "A2") == [21.0, 21.0], "new value")
        news = [r[6] for r in self.rows("news")]
        self.assertIn("Station.Speed = 20", news)
        self.assertIn("D1.Act = 21", news)
        self.assertEqual(self.alarms(), [])
        self.assertEqual({r[4] for r in self.rows("all")}, {"ARP", "TCP", "Modbus"})
        for r in self.rows("all")[-20:]:
            self.assertTrue(self.ask("telegram", name="Water", number=r[0])["about"])

    def test_tcp_counts_every_byte(self):
        """Follow both sides of each connection as a receiver does."""
        self.running()
        self.ask("plug", name="Water", device="D1", on=False)
        time.sleep(0.25)
        self.ask("plug", name="Water", device="D1", on=True)      # shorter than the TIMEOUT: only repetitions
        time.sleep(0.4)
        expected, asked = {}, {}
        for r in self.rows("all"):
            s = mb.parse(bytes.fromhex(self.ask("telegram", name="Water", number=r[0])["hex"]))
            if s is None:
                continue
            here, there, again = (s.source, s.target), (s.target, s.source), "Sent again" in r[6]
            if here in expected:
                self.assertEqual(s.seq, asked[here] if again else expected[here], r)
            if s.flags & mb.ACK and there in expected:
                self.assertEqual(s.ack, expected[there], r)
            if s.payload:
                asked[here] = s.seq
            expected[here] = s.seq + len(s.payload) + bool(s.flags & (mb.SYN | mb.FIN)) & 0xFFFFFFFF
        self.assertGreaterEqual(len(expected), 4)

    def test_only_the_unplugged_server_is_lost(self):
        self.running()
        self.ask("plug", name="Water", device="D1", on=False)
        self.until(lambda: self.values("Station", "A1", "On1") == [0.0, False], "the client notices it")
        self.until(lambda: self.values("D1", "Speed", "On") == [0.0, False], "the server notices it")
        self.assertEqual(self.online(), [False, True])
        self.assertEqual(self.values("Station", "A2"), [13.5])
        self.assertTrue(any("Sent again" in t for t in self.alarms()))
        self.assertTrue(any("No answer from D1" in t for t in self.alarms()))
        self.ask("plug", name="Water", device="D1", on=True)
        self.until(lambda: self.online() == [True, True], "again")

    def test_order_of_start_does_not_matter(self):
        self.start("D1", "D2")
        self.assertEqual(self.devices()[0]["state"], "wait")
        self.load("Station", MANAGER, "Station")
        self.until(lambda: self.online() == [True, True], "online")

    def test_a_server_that_comes_later(self):
        self.start("Station", "D1")
        self.until(lambda: self.online() == [True, False], "first server")
        self.load("D2", DRIVE, "D2")
        self.until(lambda: self.online() == [True, True], "second server")
        self.assertFalse([d for d in self.devices() if "Internal" in d["text"]])

    def test_a_server_that_was_switched_off(self):
        self.running()
        self.ask("control", name="D1", action="stop")
        self.rt.plcs.pop("D1")
        time.sleep(0.1)
        self.load("D1", DRIVE, "D1")                 # back before the TIMEOUT, but the connection is forgotten
        self.until(lambda: any("D1 does not know this connection" in t for t in self.alarms()), "reset")
        self.until(lambda: self.online() == [True, True], "again")

    def test_stop(self):
        self.running()
        self.ask("control", name="D1", action="stop")
        self.until(lambda: self.values("Station", "A1", "On1", "On2") == [0.0, False, True], "server in STOP")
        self.assertTrue(any("Refused, write coils: device failure" in t for t in self.alarms()))
        self.ask("control", name="D1", action="run")
        self.until(lambda: self.online() == [True, True], "server in RUN")
        self.ask("control", name="Station", action="stop")
        self.until(lambda: self.values("D2", "Go", "Speed", "On") == [False, 0.0, False], "client in STOP")
        self.ask("control", name="Station", action="run")
        self.until(lambda: self.online() == [True, True], "client in RUN")

    def test_new_programs(self):
        self.running()
        self.load("D1", DRIVE.replace("1.0", "2.0"), "D1")
        self.until(lambda: self.values("Station", "A1") == [14.5], "same signals")
        self.load("D1", DRIVE.replace("Speed, Act : REAL", "Speed : REAL; Act : LREAL"), "D1")
        self.until(lambda: self.devices()[0]["state"] == "error", "wrong type")
        self.until(lambda: self.values("Station", "A1", "On1", "On2") + self.values("D1", "Speed", "On") == [0.0, False, True, 0.0, False], "no old values")
        self.assertTrue(any("FIN" in r[6] for r in self.rows()))

    def test_one_direction_is_enough(self):
        for lines in ("Station.Speed => D1.Speed;", "D1.Act => Station.A1;"):
            with self.subTest(lines):
                self.start("Station", "D1", net=spec(f"SERVER D1 {lines} ONLINE => Station.On1; END_SERVER\n"))
                self.until(lambda: self.values("Station", "On1") == [True], "online")

    def test_limits(self):
        self.load("Station", "PROGRAM P VAR a : ARRAY[1..130] OF SINT; END_VAR END_PROGRAM", "a")
        self.load("D1", "PROGRAM P VAR a : ARRAY[1..130] OF SINT; END_VAR END_PROGRAM", "b")
        lines = lambda n: "SERVER D1\n" + "".join(f"Station.a[{k}] => D1.a[{k}];" for k in range(1, n + 1)) + "\nEND_SERVER\n"      # noqa: E731
        with self.assertRaisesRegex(RuntimeFault, "needs 124 holding registers. One telegram holds 123"):
            self.ask("networks", networks=[spec(lines(124))])
        self.ask("networks", networks=[spec(lines(123))])

    def test_file_for_wireshark(self):
        self.running()
        data = base64.b64decode(self.ask("pcap", name="Water"))
        self.assertEqual(struct.unpack_from("<I", data, 20)[0], 1)       # Ethernet


if __name__ == "__main__":
    unittest.main()

import time
import unittest

import helpers  # noqa: F401
from plc_notebook import ethercat as ec
from plc_notebook.project import CellError, split_cell
from plc_notebook.runtime import RuntimeFault
from plc_notebook.wire import Area
from test_network import Runs

MASTER = "PROGRAM P VAR Go : BOOL := TRUE; Speed : REAL := 12.5; A1, A2 : REAL; On1, On2 : BOOL; END_VAR END_PROGRAM"
DRIVE = "PROGRAM P VAR Go, On : BOOL; Speed, Act : REAL; END_VAR Act := Speed + 1.0; END_PROGRAM"
MAC = bytes([2, 0, 0, 0, 0, 1])


def slave(n, options="(WATCHDOG := T#80ms)"):
    return (f"SLAVE D{n} {options}\nWinder.Go => D{n}.Go; Winder.Speed => D{n}.Speed; D{n}.Act => Winder.A{n};\n"
            f"ONLINE => Winder.On{n}; ONLINE => D{n}.On;\nEND_SLAVE\n")


def network(slaves=None, master="Winder (CYCLE := T#5ms)"):
    return f"NETWORK Web : ETHERCAT\nMASTER {master};\n{slave(1) + slave(2) if slaves is None else slaves}END_NETWORK"


def spec(*args, **kw):
    return split_cell(network(*args, **kw))[0][0].network


def flat(fields):
    for f in fields:
        yield f
        yield from flat(f["sub"])


class Language(unittest.TestCase):
    def test_times(self):
        net = spec()
        self.assertEqual((net["cycle"], net["controller"], [d["name"] for d in net["devices"]], net["devices"][0]["watchdog"]), (5, "Winder", ["D1", "D2"], 80))
        net = spec(slave(1, ""), "Winder")
        self.assertEqual((net["cycle"], net["devices"][0]["watchdog"]), (10, 100))

    def test_messages(self):
        for text, part in ((network(master="Winder (CYCLE := T#0ms)"), "CYCLE is a time"), (network(master="Winder (UPDATE := T#5ms)"), "MASTER has no option"),
                           (network(slave(1, "(WATCHDOG := 3)")), "WATCHDOG is a time"), (network(slave(1, "(WATCHDOG := T#10ms)")), "longer than two cycles"),
                           (network(slave(1, "(UPDATE := T#8ms)")), "SLAVE has no option"), (network("DEVICE D1 END_DEVICE\n"), "holds MASTER and SLAVE"),
                           (network(""), "needs a SLAVE"), (network().replace("END_SLAVE\nEND", "END"), "no END_SLAVE")):
            with self.subTest(part), self.assertRaises(CellError) as e:
                split_cell(text)
            self.assertIn(part, str(e.exception))


class Telegrams(unittest.TestCase):
    """The slave controller works only on bytes, and the explanation shares no code with the building."""

    def setUp(self):
        self.out = ec.Side(Area([("M.a", "S.a", "BOOL"), ("M.b", "S.b", "DINT")], "little"))
        self.into = ec.Side(Area([("S.c", "M.c", "REAL")], "little"))

    def order(self, slaves, cmd, address, data, now=0.0):
        frame = bytearray(ec.build(MAC, [(cmd, address, data)], 1))
        for s in slaves:
            s.process(frame, now)
        return ec.parse(frame)[0]

    def started(self, state=ec.OP):
        s = ec.SlaveController()
        self.order([s], ec.APWR, ec.at_position(0, ec.ADDRESS), (1001).to_bytes(2, "little"))
        for register, data in ((ec.AL_CONTROL, b"\2\0"), (ec.SYNC, ec.sync_managers(self.out.size, self.into.size)), (ec.DOG_TIME, (500).to_bytes(2, "little")),
                               (ec.FMMU, ec.memory_units(ec.LOGICAL, self.out.size, self.into.size)), (ec.AL_CONTROL, b"\4\0"), (ec.AL_CONTROL, b"\x08\0")):
            if register != ec.AL_CONTROL or data[0] <= state:
                self.assertEqual(self.order([s], ec.FPWR, ec.at_address(1001, register), data).wkc, 1)
        self.assertEqual(s.state, state)
        return s

    def test_lowest_byte_first(self):
        self.assertEqual(self.out.pack([True, 1], True).hex(), "010101000000")
        self.assertEqual(self.out.unpack(self.out.pack([True, -5], True)), ([True, -5], True))
        self.assertEqual(self.out.unpack(self.out.pack([True, -5], False)), ([False, 0], False))

    def test_addressing_by_position_and_for_all(self):
        line = [ec.SlaveController() for _ in range(3)]
        for k in range(3):
            self.assertEqual(self.order(line, ec.APWR, ec.at_position(k, ec.ADDRESS), bytes([10 + k, 0])).wkc, 1)
        self.assertEqual([s.number(ec.ADDRESS, 2) for s in line], [10, 11, 12])
        self.order(line, ec.FPWR, ec.at_address(11, ec.AL_CONTROL), b"\2\0")
        answer = self.order(line, ec.BRD, ec.at_position(0, ec.AL_STATUS), bytes(2))
        self.assertEqual((answer.data[0], answer.wkc), (ec.INIT | ec.PREOP, 3))
        self.assertEqual(self.order(line, ec.FPRD, ec.at_address(99, ec.AL_STATUS), bytes(2)).wkc, 0)

    def test_process_data(self):
        s = self.started()
        s.ram[ec.in_ram(self.out.size):ec.in_ram(self.out.size) + self.into.size] = self.into.pack([2.5], True)
        sent = self.out.pack([True, 7], True)
        answer = self.order([s], ec.LRW, ec.LOGICAL.to_bytes(4, "little"), sent + bytes(self.into.size))
        self.assertEqual(answer.wkc, 3)
        self.assertEqual(self.into.unpack(answer.data[self.out.size:]), ([2.5], True))
        self.assertEqual(self.out.unpack(s.ram[ec.OUT_RAM:ec.OUT_RAM + self.out.size]), ([True, 7], True))
        self.assertEqual(self.order([s], ec.LRW, (ec.LOGICAL + ec.STRIDE).to_bytes(4, "little"), bytes(11)).wkc, 0)

    def test_states(self):
        s = ec.SlaveController()
        want = lambda state: self.order([s], ec.APWR, ec.at_position(0, ec.AL_CONTROL), bytes([state, 0]))      # noqa: E731
        want(ec.OP)
        self.assertEqual((s.state, s.number(ec.AL_STATUS + 4, 2)), (ec.INIT | ec.FAULT, ec.BAD_CHANGE))
        want(ec.PREOP)                               # not without acknowledging
        self.assertEqual(s.state, ec.INIT | ec.FAULT)
        want(ec.PREOP | ec.FAULT)
        self.assertEqual(s.state, ec.PREOP)
        want(ec.SAFEOP)
        self.assertEqual(s.number(ec.AL_STATUS + 4, 2), ec.NO_OUTPUTS)

    def test_watchdog(self):
        s = self.started()
        self.assertFalse(s.check_watchdog(49))
        self.assertTrue(s.check_watchdog(50))
        self.assertFalse(s.check_watchdog(60))       # reported once
        self.assertEqual((s.state, s.number(ec.AL_STATUS + 4, 2)), (ec.SAFEOP | ec.FAULT, ec.DOG_EXPIRED))

    def test_every_byte_is_explained(self):
        image = {ec.LOGICAL: ec.Block("S", self.out, self.into)}
        fixed = lambda register: ec.at_address(1001, register)      # noqa: E731
        orders = [(ec.APWR, ec.at_position(1, ec.ADDRESS), b"\xe9\x03"), (ec.FPRD, fixed(ec.AL_STATUS), bytes([0x14, 0, 0, 0, 0x1B, 0])),
                  (ec.FPWR, fixed(ec.AL_CONTROL), b"\x11\0"), (ec.FPWR, fixed(ec.EEPROM), bytes([0, 1, 8, 0, 0, 0])), (ec.FPRD, fixed(ec.EEPROM), bytes(14)),
                  (ec.FPWR, fixed(ec.SYNC), ec.sync_managers(6, 5)), (ec.FPWR, fixed(ec.DOG_TIME), b"\xe8\3"), (ec.FPWR, fixed(ec.FMMU), ec.memory_units(ec.LOGICAL, 6, 5)),
                  (ec.LRW, ec.LOGICAL.to_bytes(4, "little"), self.out.pack([True, 7], True) + self.into.pack([2.5], True)), (ec.BRD, ec.at_position(0, ec.AL_STATUS), b"\x0c\0")]
        for orders in [[o] for o in orders] + [orders]:
            frame = ec.build(MAC, orders, 5)
            for back in (False, True):
                fields, _, info = ec.explain(frame, image, back)
                self.assertNotIn("broken", info)
                every = list(flat(fields))
                self.assertFalse([f for f in every if "unknown" in f["v"]])
                covered = [k for f in every if not f["sub"] for k in range(*f["at"])]
                self.assertEqual(set(covered), set(range(len(frame))))
        self.assertIn("watchdog expired", info)
        self.assertIn("SAFEOP and OP", info)
        for n in range(len(frame)):
            ec.explain(frame[:n], image, True)       # broken telegrams are no error


class Exchange(Runs):
    def start(self, *names):
        for name in names:
            self.load(name, MASTER if name == "Winder" else DRIVE, name)
        self.ask("networks", networks=[spec()])

    def devices(self):
        return self.ask("network", name="Web")["devices"]

    def online(self):
        return [d["online"] for d in self.devices()]

    def until(self, check, what, seconds=6):
        end = time.time() + seconds
        while not check():
            self.assertLess(time.time(), end, f"{what}: {self.devices()}")
            time.sleep(0.01)

    def rows(self, what="setup"):
        return self.ask("telegrams", name="Web", since=0, what=what, limit=400)["rows"]

    def test_signals_arrive(self):
        self.start("Winder", "D1", "D2")
        self.until(lambda: self.online() == [True, True], "online")
        self.until(lambda: self.values("Winder", "A1", "A2") == [13.5, 13.5], "both answers")
        self.assertEqual(self.values("D2", "Go", "Speed", "On"), [True, 12.5, True])
        self.assertTrue(self.devices()[1]["detail"].startswith("OP,"))
        self.ask("write", name="Winder", items=[["Speed", "20.0"]])
        self.until(lambda: self.values("Winder", "A2") == [21.0], "new value")
        news = [r[6] for r in self.rows("news")]
        self.assertIn("Winder.Speed = 20", news)
        for text in ("D1.Act = 21", "D2.Act = 21"):  # in the same telegram or in two
            self.assertIn(text, ", ".join(news))
        t = self.ask("telegram", name="Web", number=self.rows("all")[-1][0])
        self.assertTrue(t["about"])

    def test_the_second_cable(self):
        self.start("Winder", "D1", "D2")
        self.until(lambda: self.online() == [True, True], "online")
        self.ask("plug", name="Web", device="D2", on=False)
        self.until(lambda: self.values("Winder", "A2", "On2") == [0.0, False], "the master notices it")
        self.until(lambda: self.values("D2", "Speed", "On") == [0.0, False], "the watchdog of the slave")
        self.assertEqual(self.online(), [True, False])
        self.assertIn("SAFEOP, with error", self.devices()[1]["detail"])
        self.assertEqual([r[6] for r in self.rows() if r[-1] == "alarm"], ["No answer from D2: working counter too small"])
        self.ask("plug", name="Web", device="D2", on=True)
        self.until(lambda: self.online() == [True, True], "again")
        self.assertTrue(any("acknowledge error" in r[6] for r in self.rows()))

    def test_the_first_cable_cuts_off_both(self):
        self.start("Winder", "D1", "D2")
        self.until(lambda: self.online() == [True, True], "online")
        self.ask("plug", name="Web", device="D1", on=False)
        self.until(lambda: self.values("D1", "On") + self.values("D2", "On") == [False, False], "both watchdogs")
        self.assertEqual(self.online(), [False, False])
        self.assertIn("interrupted before D1", self.devices()[1]["text"])
        self.assertIn("does not come back", next(r[6] for r in self.rows() if r[-1] == "alarm"))
        self.ask("plug", name="Web", device="D1", on=True)
        self.until(lambda: self.online() == [True, True], "again")

    def test_order_of_start_does_not_matter(self):
        self.start("D1", "D2")
        self.assertEqual(self.devices()[0]["state"], "wait")
        self.load("Winder", MASTER, "Winder")
        self.until(lambda: self.online() == [True, True], "online")

    def test_stop(self):
        self.start("Winder", "D1", "D2")
        self.until(lambda: self.online() == [True, True], "online")
        self.ask("control", name="D1", action="stop")
        self.until(lambda: self.values("Winder", "A1", "On1", "On2") == [0.0, False, True], "slave in STOP")
        self.assertIn("OP,", self.devices()[0]["detail"])
        self.ask("control", name="Winder", action="stop")
        self.until(lambda: self.values("D2", "Go", "Speed", "On") == [False, 0.0, False], "master in STOP")

    def test_new_programs(self):
        self.start("Winder", "D1", "D2")
        self.until(lambda: self.online() == [True, True], "online")
        self.load("D1", DRIVE.replace("1.0", "2.0"), "D1")
        self.until(lambda: self.values("Winder", "A1") == [14.5], "same signals")
        self.load("D1", DRIVE.replace("Speed, Act : REAL", "Speed : REAL; Act : LREAL"), "D1")
        self.until(lambda: self.devices()[0]["state"] == "error", "wrong type")
        self.assertEqual(self.values("Winder", "A1", "On1", "On2"), [0.0, False, True])
        with self.assertRaisesRegex(RuntimeFault, "same type"):
            self.ask("networks", networks=[dict(spec(), name="Other")])

    def test_many_signals_need_two_telegrams(self):
        n = 150
        self.load("Winder", f"PROGRAM P VAR a, b : ARRAY[1..{n}] OF REAL; END_VAR a[{n}] := 5.0; END_PROGRAM", "a")
        slaves = ""
        for s in ("D1", "D2"):
            self.load(s, f"PROGRAM P VAR a : ARRAY[1..{n}] OF REAL; END_VAR END_PROGRAM", s)
            slaves += f"SLAVE {s}\n" + "".join(f"Winder.{'a' if s == 'D1' else 'b'}[{k}] => {s}.a[{k}];" for k in range(1, n + 1)) + "\nEND_SLAVE\n"
        self.ask("networks", networks=[spec(slaves)])
        self.until(lambda: self.values("D1", f"a[{n}]") == [5.0] and self.online() == [True, True], "values")


if __name__ == "__main__":
    unittest.main()

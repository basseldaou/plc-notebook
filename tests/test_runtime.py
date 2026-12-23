import json
import socket
import threading
import time
import unittest

import helpers
from plc_notebook.client import Client, stop_runtime
from plc_notebook.runtime import RuntimeFault, runtime_dir


def load(client, name, source=helpers.CONVEYOR, cycle_ms=10, program="PLC_PRG"):
    return client.call("download", name=name, source=source, origins=[[1, "In [1]", 1]], cycle_ms=cycle_ms,
                       program=program)


def values(client, name):
    return {r["name"]: r["value"] for r in client.call("snapshot", name=name)["variables"]}


class RuntimeTest(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        stop_runtime()

    def setUp(self):
        self.a, self.b = Client("a.ipynb"), Client("b.ipynb")
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)

    def test_parallel_start_gives_one_runtime(self):
        stop_runtime()
        clients = [Client(f"n{i}") for i in range(4)]
        found = []

        def go(c):
            c.call("list")
            found.append(json.loads((runtime_dir() / "plc-runtime.json").read_text())["pid"])
        threads = [threading.Thread(target=go, args=(c,)) for c in clients]
        [t.start() for t in threads]
        [t.join() for t in threads]
        load(clients[0], "Shared")
        for c in clients:
            self.assertIn("Shared", [p["name"] for p in c.call("list")])
            c.close()
        self.assertEqual(len(found), 4)

    def test_two_notebooks_share_one_plc(self):
        load(self.a, "Line1")
        self.b.call("write", name="line1", items=[["StartBtn", "TRUE"]])
        time.sleep(0.2)
        self.assertEqual(values(self.a, "Line1")["Motor"], "TRUE")

    def test_name_clash_and_takeover(self):
        load(self.a, "Clash")
        with self.assertRaisesRegex(RuntimeFault, "belongs to another open notebook"):
            load(self.b, "Clash")
        self.a.close()
        time.sleep(0.3)
        load(self.b, "Clash")

    def test_unchanged_program_keeps_running(self):
        self.assertTrue(load(self.a, "Same")["changed"])
        time.sleep(0.1)
        again = load(self.a, "Same")
        self.assertFalse(again["changed"])
        self.assertGreater(again["cycles"], 0)

    def test_step_is_repeatable(self):
        load(self.a, "Step")
        for _ in range(2):
            self.a.call("control", name="Step", action="reset")
            self.a.call("write", name="Step", items=[["StartBtn", "TRUE"]])
            self.a.call("control", name="Step", action="step", count=300)
            self.assertEqual(values(self.a, "Step")["delay.Q"], "FALSE")
            info = self.a.call("control", name="Step", action="step", count=1)
            self.assertEqual((info["cycles"], info["time_ms"], info["state"]), (301, 3010, "STOP"))
            self.assertEqual(values(self.a, "Step")["delay.Q"], "TRUE")

    def test_retain_survives_reset_and_a_changed_program(self):
        text = "PROGRAM PLC_PRG\nVAR RETAIN\n  P : ARRAY[1..2] OF LREAL := [1.0, 2.0];\n  Q : %s;\nEND_VAR\nVAR\n  a : INT := 5;\nEND_VAR\n%sEND_PROGRAM"
        c = Client("retain test")
        self.addCleanup(c.close)

        def load(kind, body=""):
            c.call("download", name="Retain", source=text % (kind, body), origins=[], cycle_ms=10, program="PLC_PRG")

        def values():
            return [r[1] for r in c.call("values", name="Retain", paths=["P[1]", "P[2]", "Q", "a"])["rows"]]
        load("INT")
        c.call("write", name="Retain", items=[["P[1]", "7.5"], ["Q", "3"], ["a", "9"]])
        c.call("control", name="Retain", action="reset")
        self.assertEqual(values(), [7.5, 2.0, 3, 5])
        load("INT", ";\n")
        self.assertEqual(values(), [7.5, 2.0, 3, 5])
        load("DINT")                                 # another type: starts new
        self.assertEqual(values(), [7.5, 2.0, 0, 5])

    def test_step_needs_stop(self):
        load(self.a, "Busy")
        with self.assertRaisesRegex(RuntimeFault, "Stop the PLC"):
            self.a.call("control", name="Busy", action="step", count=1)

    def test_writes_are_all_or_nothing(self):
        load(self.a, "Atomic")
        for bad in (["Speed", "99999"], ["Nope", "1"], ["Limit", "8"], ["delay", "1"], ["%QX9.9", "1"]):
            with self.subTest(bad), self.assertRaises(RuntimeFault):
                self.a.call("write", name="Atomic", items=[["Speed", "42"], bad])
        self.assertEqual(values(self.a, "Atomic")["Speed"], "5")

    def test_fault_reports_cell_and_recovers(self):
        bad = "PROGRAM PLC_PRG\nVAR t : ARRAY[0..2] OF INT; i : INT; END_VAR\ni := i + 1;\nt[i] := 1;\nEND_PROGRAM"
        load(self.a, "Faulty", bad)
        time.sleep(0.2)
        s = self.a.call("snapshot", name="Faulty")
        self.assertEqual((s["state"], s["fault"]["where"]), ("FAULT", "In [1], line 4"))
        with self.assertRaisesRegex(RuntimeFault, "RESET"):
            self.a.call("control", name="Faulty", action="run")
        self.assertEqual(load(self.a, "Faulty")["state"], "RUN")

    def test_trace(self):
        load(self.a, "Trace")
        self.a.call("control", name="Trace", action="reset")
        self.a.call("write", name="Trace", items=[["StartBtn", "TRUE"]])
        self.a.call("control", name="Trace", action="step", count=400)
        r = self.b.call("trace", name="Trace", signals={"Motor": 0, "delay.Q": 0})
        self.assertEqual([(s["t"], s["v"]) for s in r["signals"]], [([0], [True]), ([0, 3000], [False, True])])
        self.assertEqual(r["info"]["time_ms"], 4000)
        with self.assertRaisesRegex(RuntimeFault, "Nope"):
            self.b.call("trace", name="Trace", signals={"Nope": 0})
        self.a.call("control", name="Trace", action="reset")           # PLC time restarts: the view must too
        again = self.b.call("trace", name="Trace", signals={"Motor": 1}, epoch=r["epoch"])
        self.assertNotEqual(again["epoch"], r["epoch"])
        self.assertTrue(again["signals"][0]["restart"])

    def test_real_time_rate(self):
        load(self.a, "Clock")
        s0, t0 = self.a.call("snapshot", name="Clock"), time.perf_counter()
        time.sleep(3)
        s1, t1 = self.a.call("snapshot", name="Clock"), time.perf_counter()
        self.assertAlmostEqual((s1["time_ms"] - s0["time_ms"]) / 1000, t1 - t0, delta=0.05)
        print(f"\n10 ms task, 3 s: {s1['cycles'] - s0['cycles']} cycles, {s1['overruns'] - s0['overruns']} missed")

    def test_wrong_token_is_refused(self):
        self.a.call("list")
        port = json.loads((runtime_dir() / "plc-runtime.json").read_text())["port"]
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
            s.sendall(b'{"token": "wrong", "owner": "x"}\n{"op": "list"}\n')
            try:
                self.assertEqual(s.recv(100), b"")
            except ConnectionError:
                pass


if __name__ == "__main__":
    unittest.main()

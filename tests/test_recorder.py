import time
import unittest

import helpers
from plc_notebook import recorder
from plc_notebook.engine import VirtualPLC
from plc_notebook.recorder import Recorder


def run(source, cycles, before=None, cycle_ms=10):
    plc = VirtualPLC(source, cycle_ms=cycle_ms, verbose=False)
    rec = Recorder(plc, 1)
    for i in range(cycles):
        if before:
            before(plc, i)
        t = plc.rt.now
        plc.scan()
        rec.record(t)
    return plc, rec


def signal(rec, name, since=0, epoch=1):
    return rec.read({name: since}, epoch)["signals"][0]


class RecorderTest(unittest.TestCase):
    def test_every_edge_is_recorded_at_its_cycle(self):
        # Start is pressed for exactly one 10 ms cycle, at 50 ms.
        _, rec = run(helpers.CONVEYOR, 400, lambda p, i: p.set("StartBtn", i == 5))
        s = signal(rec, "StartBtn")
        self.assertEqual((s["t"], s["v"], s["role"], s["kind"]), ([0, 50, 60], [False, True, False], "input", "bool"))
        self.assertEqual(signal(rec, "Motor")["t"], [0, 50])
        self.assertEqual(signal(rec, "Motor")["role"], "output")
        self.assertEqual(signal(rec, "delay.Q")["t"], [0, 3050])        # TON 3 s
        self.assertEqual(signal(rec, "delay.ET")["kind"], "time")

    def test_incremental_reads_have_no_gaps(self):
        plc, rec = run("PROGRAM PLC_PRG VAR a : DINT; END_VAR a := a + 1; END_PROGRAM", 10)
        got = signal(rec, "a", 0)
        for _ in range(5):
            t = plc.rt.now
            plc.scan()
            rec.record(t)
        rest = signal(rec, "a", got["next"])
        self.assertFalse(rest["restart"])
        self.assertEqual(got["v"] + rest["v"], list(range(1, 16)))

    def test_long_history_is_trimmed_and_chunked(self):
        old = recorder.MAX_CHANGES, recorder.CHUNK
        recorder.MAX_CHANGES, recorder.CHUNK = 100, 30
        try:
            _, rec = run("PROGRAM PLC_PRG VAR a : DINT; END_VAR a := a + 1; END_PROGRAM", 450)
            values, since, more, epoch = [], 0, True, None
            while more:
                r = rec.read({"a": since}, epoch)
                s = r["signals"][0]
                values = s["v"] if s["restart"] else values + s["v"]
                since, more, epoch = s["next"], r["more"], r["epoch"]
            self.assertEqual(values, list(range(351, 451)))
        finally:
            recorder.MAX_CHANGES, recorder.CHUNK = old

    def test_extra_signals_enums_and_errors(self):
        src = ("TYPE E : (IDLE, BUSY); END_TYPE\nPROGRAM PLC_PRG VAR s : E; b : ARRAY[1..3] OF INT; r : REAL; d : TON; "
               "END_VAR s := E.BUSY; b[2] := 7; r := SQRT(-1.0); END_PROGRAM")
        plc, rec = run(src, 1)
        self.assertEqual(signal(rec, "s")["labels"], {"0": "IDLE", "1": "BUSY"})
        self.assertEqual(signal(rec, "r")["v"], [None])                 # NaN is not valid JSON
        self.assertEqual(signal(rec, "b[2]")["v"], [])                  # recorded from now on
        plc.scan()
        rec.record(10)
        self.assertEqual(signal(rec, "b[2]")["v"], [7])
        for bad in ("nope", "d", "b", "%IX9.9"):
            with self.subTest(bad), self.assertRaises(KeyError):
                rec.want(bad)
        with self.assertRaises(Exception):
            rec.want("b[9]")
        self.assertEqual(Recorder(plc, 2, ["b[2]", "gone"]).extra, ["b[2]"])

    def test_cost_per_cycle(self):
        names = [f"v{i}" for i in range(200)]
        src = "PROGRAM PLC_PRG VAR " + ", ".join(names) + " : INT; END_VAR v0 := v0 + 1; END_PROGRAM"
        plc, rec = run(src, 1)
        t0 = time.perf_counter()
        for i in range(2000):
            rec.record(i)
        us = (time.perf_counter() - t0) / 2000 * 1e6
        print(f"\nrecording 200 variables: {us:.0f} us per cycle")
        self.assertLess(us, 500)


if __name__ == "__main__":
    unittest.main()

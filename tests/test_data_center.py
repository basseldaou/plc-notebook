"""The AI Data Center: the control must keep its promises in every failure that the notebook and the wiki describe."""
import json
import subprocess
import sys
import unittest

import helpers

RUN = """
import asyncio, json, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import browser
browser.host = lambda text: None
cells = ["".join(c["source"]) for c in json.load(open(sys.argv[3], encoding="utf-8"))["cells"] if c["cell_type"] == "code"][:3]
NAMES = ["q_bServersOn", "q_eSource", "q_fAllowed", "q_bThrottled", "q_bPumpFault1", "s_fbHall.q_fItPower", "s_fbHall.q_fFlow", "s_fbHall.q_fCold", "s_fbHall.q_fChip", "s_fbPower.q_fGrid", "s_fbPower.q_fGenerator", "s_fbPower.q_fBattery", "s_fbPower.q_fCharge"]
client = browser.Client("t")

async def main():
    out = {}
    for name, steps in json.load(sys.stdin).items():
        for i, c in enumerate(cells):
            assert json.loads(await browser.run_cell("n", str(i), c))["ok"]
        await browser.run_cell("n", "x", "STOP;\\nRESET;")
        seen = out[name] = []
        for orders, seconds in steps:
            if orders:
                assert json.loads(await browser.run_cell("n", "x", orders))["ok"], orders
            for _ in range(seconds * 5):
                await browser.run_cell("n", "s", "STEP 10;")
                seen.append(client.call("read", name="DataCenter", paths=NAMES)["variables"])
        browser.restart("n")
    print(json.dumps(out))
asyncio.run(main())
"""
RESET = "i_bResetBtn := TRUE;\nSTEP 2;\ni_bResetBtn := FALSE;"
PLAN = {
    "normal": [("", 60)],
    "rough": [("i_bSmoothing := FALSE;", 60)],
    "pump": [("", 40), ("i_bPump1Breaks := TRUE;", 20), ("i_bPump1Breaks := FALSE;\n" + RESET, 20)],
    "pumps": [("", 40), ("i_bPump1Breaks := TRUE;\ni_bPump2Breaks := TRUE;", 60), ("i_bPump1Breaks := FALSE;\ni_bPump2Breaks := FALSE;\n" + RESET, 20), (RESET, 30)],
    "grid": [("", 20), ("i_bGridBreaks := TRUE;", 40), ("i_bGridBreaks := FALSE;", 30)],
    "dark": [("", 20), ("i_bGridBreaks := TRUE;\ni_bEngineBreaks := TRUE;", 160), ("i_bGridBreaks := FALSE;", 10), (RESET, 10)],
    "summer": [("i_fOutdoor := 40.0;\ni_bTraining := FALSE;\ni_fLoad := 100.0;", 60), ("i_bPump1Breaks := TRUE;", 20)],
}


class DataCenter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", RUN, str(helpers.ROOT / "demo"), str(helpers.ROOT / "src"), str(helpers.ROOT / "notebooks" / "22_ai_data_center.ipynb")],
                             input=json.dumps(PLAN), capture_output=True, text=True, encoding="utf-8", timeout=120)
        if out.returncode:
            raise AssertionError(out.stderr[-3000:])
        names = RUN.split("NAMES = [")[1].split("]")[0].replace('"', "").split(", ")
        def value(v):
            v = v["value"] if isinstance(v, dict) else v
            try:
                return {"TRUE": True, "FALSE": False}[v] if v in ("TRUE", "FALSE") else float(v)
            except ValueError:
                return v
        cls.runs = {k: [dict(zip(names, map(value, row))) for row in rows] for k, rows in json.loads(out.stdout.splitlines()[-1]).items()}

    def part(self, run, start, end=None):
        """The values between two times in seconds"""
        return self.runs[run][start * 5:end and end * 5]

    def swing(self, rows, name):
        return max(r[name] for r in rows) - min(r[name] for r in rows)

    def test_normal(self):
        rows = self.part("normal", 40)
        self.assertTrue(all(r["q_bServersOn"] and not r["q_bThrottled"] and abs(r["s_fbHall.q_fCold"] - 30) < 1.5 and r["s_fbHall.q_fChip"] < 70 for r in rows))
        self.assertGreater(self.swing(rows, "s_fbHall.q_fItPower"), 500)
        self.assertLess(self.swing(rows, "s_fbPower.q_fGrid"), 200)
        self.assertGreater(self.swing(self.part("rough", 40), "s_fbPower.q_fGrid"), 500)

    def test_power_balance(self):
        for name, rows in self.runs.items():
            for r in rows:
                rest = r["s_fbPower.q_fGrid"] + r["s_fbPower.q_fGenerator"] - r["s_fbPower.q_fBattery"] - r["s_fbHall.q_fItPower"]
                self.assertTrue(4.9 < rest < 65.1, (name, rest))                  # pumps and fans

    def test_second_pump_takes_over(self):
        rows = self.part("pump", 40, 60)
        dry = [r["s_fbHall.q_fFlow"] < 100 for r in rows]
        self.assertTrue(0.8 < sum(dry) / 5 < 2.6, sum(dry))
        self.assertTrue(rows[-1]["q_bPumpFault1"] and rows[-1]["s_fbHall.q_fFlow"] > 700)
        self.assertTrue(all(r["q_bServersOn"] and r["s_fbHall.q_fChip"] < 80 for r in rows))
        self.assertFalse(self.runs["pump"][-1]["q_bPumpFault1"])

    def test_no_pump(self):
        rows = self.part("pumps", 40, 100)
        off = next(k for k, r in enumerate(rows) if not r["q_bServersOn"]) / 5
        self.assertTrue(15 < off < 45, off)
        self.assertLess(max(r["s_fbHall.q_fChip"] for r in rows), 95.5)
        self.assertTrue(self.runs["pumps"][-1]["q_bServersOn"])

    def test_grid_fails(self):
        rows = self.part("grid", 20, 60)
        first = next(k for k, r in enumerate(rows) if r["s_fbPower.q_fGenerator"] > 1) / 5
        self.assertTrue(7 < first < 10, first)
        self.assertTrue(all(r["q_bServersOn"] and r["s_fbPower.q_fGrid"] == 0 and r["s_fbPower.q_fCharge"] > 50 for r in rows))
        self.assertGreater(self.runs["grid"][-1]["s_fbPower.q_fGrid"], 500)

    def test_grid_and_generator_fail(self):
        rows = self.part("dark", 20, 180)
        less = next(k for k, r in enumerate(rows) if r["q_fAllowed"] < 11) / 5
        self.assertTrue(30 < less < 50, less)
        self.assertFalse(rows[-1]["q_bServersOn"])
        self.assertGreater(rows[-1]["s_fbPower.q_fCharge"], 3)
        self.assertTrue(self.runs["dark"][-1]["q_bServersOn"])

    def test_hot_day(self):
        before, rows = self.part("summer", 50, 60), self.part("summer", 60)
        self.assertFalse(any(r["q_bThrottled"] for r in before))
        self.assertTrue(any(r["q_bThrottled"] for r in rows) and all(r["q_bServersOn"] for r in rows))
        self.assertFalse(rows[-1]["q_bThrottled"])


if __name__ == "__main__":
    unittest.main()

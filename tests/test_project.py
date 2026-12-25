import os
import unittest
from pathlib import Path

import helpers
from plc_notebook.config import parse_config
from plc_notebook.engine import STError, VirtualPLC
from plc_notebook.project import CellError, Project, split_cell
from plc_notebook.runtime import RuntimeFault, parse_value

CONFIG = """CONFIGURATION Line1
  RESOURCE CPU ON VirtualPLC
    TASK Fast (INTERVAL := {}, PRIORITY := 2);
    PROGRAM Main WITH Fast : PLC_PRG;
  END_RESOURCE
END_CONFIGURATION"""


class Engine(unittest.TestCase):
    def test_own_programs_run(self):
        folder = os.environ.get("PLC_NOTEBOOK_ST_FILES")
        if not folder:
            self.skipTest("PLC_NOTEBOOK_ST_FILES does not name a folder with .st files")
        files = sorted(Path(folder).glob("*.st"))
        self.assertTrue(files, "no .st files in PLC_NOTEBOOK_ST_FILES")
        for f in files:
            with self.subTest(f.name):
                plc = VirtualPLC(f.read_text(encoding="utf-8"), verbose=False)
                for _ in range(200):
                    plc.scan()
                self.assertEqual(plc.state, "RUN", plc.fault)

    def test_timer_is_exact(self):
        plc = VirtualPLC(helpers.CONVEYOR, cycle_ms=10, verbose=False)
        plc.set("StartBtn", True)
        for _ in range(300):
            plc.scan()
        self.assertFalse(plc.get("delay.Q"))
        plc.scan()
        self.assertTrue(plc.get("delay.Q"))

    def test_arithmetic(self):
        plc = VirtualPLC("PROGRAM PLC_PRG VAR a, b : INT; u : USINT := 250; END_VAR a := 7 / 2; b := -7 / 2; "
                         "u := u + 10; END_PROGRAM", verbose=False)
        plc.scan()
        self.assertEqual((plc.get("a"), plc.get("b"), plc.get("u")), (3, -3, 4))

    def test_qualified_enums(self):
        q = "{attribute 'qualified_only'}\n"
        prog = "PROGRAM PLC_PRG VAR x : A; END_VAR x := %s; END_PROGRAM"
        types = f"{q}TYPE A : (Off, On); END_TYPE\n{q}TYPE B : (On, Off); END_TYPE\n"
        plc = VirtualPLC(types + prog % "A.On", verbose=False)
        plc.scan()
        self.assertEqual(plc.get("x"), 1)
        with self.assertRaises(Exception):
            VirtualPLC(types + prog % "On", verbose=False)

    def test_endless_for_faults(self):
        plc = VirtualPLC("PROGRAM PLC_PRG VAR i : DINT; END_VAR FOR i := 0 TO 2000000000 DO ; END_FOR END_PROGRAM",
                         verbose=False, max_loops=1000)
        plc.scan()
        self.assertEqual(plc.state, "FAULT")


class Configuration(unittest.TestCase):
    def test_valid(self):
        c = parse_config(CONFIG.format("T#20ms"))
        self.assertEqual((c.name, c.cycle_ms, c.priority, c.program), ("Line1", 20, 2, "PLC_PRG"))

    def test_bad_intervals(self):
        for bad in ("T#0ms", "T#500us", "T#1.5ms", "10"):
            with self.subTest(bad), self.assertRaises(STError):
                parse_config(CONFIG.format(bad))

    def test_several_tasks(self):
        text = CONFIG.format("T#10ms").replace("    PROGRAM", "    TASK Slow (INTERVAL := T#1s);\n    PROGRAM Second WITH Slow : Other;\n    PROGRAM", 1)
        self.assertEqual([t.name for t in parse_config(text).tasks], [parse_config(CONFIG.format("T#10ms")).tasks[0].name, "Slow"])


class Cells(unittest.TestCase):
    def build(self, *cells):
        p = Project("PLC")
        for i, text in enumerate(cells):
            p.update(split_cell(text)[0], f"c{i}", f"In [{i + 1}]")
        return p

    def test_commands(self):
        _, cmds = split_cell("STOP\nRESET;\nStartBtn := TRUE; buf[2] := -5; %IX0.1 := 1;\nSTEP 10; SHOW a, delay.ET;")
        self.assertEqual([(c.name, c.args) for c in cmds],
                         [("STOP", []), ("RESET", []), ("WRITE", ["StartBtn", "TRUE"]), ("WRITE", ["buf[2]", "-5"]),
                          ("WRITE", ["%IX0.1", "1"]), ("STEP", [10]), ("SHOW", ["a", "delay.ET"])])

    def test_variable_named_like_a_command(self):
        self.assertEqual(split_cell("Stop := TRUE;")[1][0].name, "WRITE")

    def test_python_is_refused(self):
        with self.assertRaisesRegex(CellError, "line 1"):
            split_cell("import os")
        with self.assertRaises(CellError):
            split_cell("PROGRAM P\nVAR END_VAR")

    def test_error_points_into_the_right_cell(self):
        p = self.build("FUNCTION_BLOCK FB_A\nVAR_INPUT x : BOOL; END_VAR\nEND_FUNCTION_BLOCK",
                       "// comment\n\nPROGRAM PLC_PRG\nVAR a : INT; END_VAR\na := b;\nEND_PROGRAM")
        with self.assertRaisesRegex(CellError, r"In \[2\], line 5: Unknown identifier 'b'"):
            p.build()

    def test_rerun_replaces_and_removes(self):
        p = self.build("VAR_GLOBAL g : INT; END_VAR", helpers.CONVEYOR)
        p.update(split_cell("VAR_GLOBAL h : INT; END_VAR")[0], "c0", "In [3]")
        source = p.build()[0]
        self.assertIn("h : INT", source)
        self.assertNotIn("g : INT", source)
        self.assertEqual(p.update(split_cell(helpers.CONVEYOR)[0], "other", "In [4]"), ["PLC_PRG"])
        self.assertEqual(p.build()[0].count("PROGRAM PLC_PRG"), 1)

    def test_configuration_selects_program(self):
        two = helpers.CONVEYOR.replace("PLC_PRG", "A") + helpers.CONVEYOR.replace("PLC_PRG", "B")
        with self.assertRaisesRegex(CellError, "Several programs"):
            self.build(two).build()
        cfg = CONFIG.format("T#10ms").replace("PLC_PRG", "B")
        self.assertEqual(self.build(two, cfg).build()[2].program, "B")
        with self.assertRaisesRegex(CellError, "only has"):
            self.build(helpers.CONVEYOR, cfg).build()


class Values(unittest.TestCase):
    def test_good(self):
        enums = {"E": {0: "IDLE", 5: "BUSY"}}
        for ts, text, want in (("BOOL", "true", True), ("BOOL", "0", False), ("INT", "-5", -5), ("WORD", "16#FF", 255),
                               ("REAL", "2.5", 2.5), ("LREAL", "3", 3.0), ("TIME", "T#1s500ms", 1500),
                               ("ENUM:E", "E.Busy", 5), ("STRING", "'hi'", "hi")):
            with self.subTest(ts=ts, text=text):
                self.assertEqual(parse_value(ts, text, enums), want)

    def test_bad(self):
        for ts, text in (("BOOL", "2"), ("INT", "40000"), ("INT", "1.5"), ("TIME", "5"), ("ENUM:E", "X"),
                         ("REAL", "1e99"), ("INT", ""), ("INT", "1 2")):
            with self.subTest(ts=ts, text=text), self.assertRaises(RuntimeFault):
                parse_value(ts, text, {"E": {0: "IDLE"}})


if __name__ == "__main__":
    unittest.main()

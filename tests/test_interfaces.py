import unittest

import helpers
from plc_notebook.engine import STCompileError, VirtualPLC
from plc_notebook.project import CellError, split_cell

ITF = """INTERFACE I_Drive
    PROPERTY Speed : REAL
        GET
        END_GET
        SET
        END_SET
    END_PROPERTY
    METHOD Start : BOOL
    VAR_INPUT
        Limit : REAL := 100.0;
    END_VAR
    END_METHOD
END_INTERFACE
"""
DRIVE = """FUNCTION_BLOCK FB_{0} IMPLEMENTS I_Drive
VAR
    actual : REAL;
    starts : INT;
END_VAR
VAR_OUTPUT
    Running : BOOL;
END_VAR
Running := actual > 0.0;

METHOD Start : BOOL
VAR_INPUT
    Limit : REAL := 100.0;
END_VAR
VAR
    n : INT;
END_VAR
n := n + 1;                 // locals start afresh in every call
starts := starts + n;
IF actual > Limit THEN
    Start := FALSE;
    RETURN;
END_IF
Speed := Limit * {1};         // own property
Start := TRUE;
END_METHOD

PROPERTY Speed : REAL
GET
    Speed := actual;
END_GET
SET
    actual := LIMIT(0.0, Speed, 500.0);
END_SET
END_PROPERTY

PROPERTY Starts2 : INT
GET
    Starts2 := starts;
END_GET
END_PROPERTY

METHOD PRIVATE Secret
actual := 0.0;
END_METHOD
END_FUNCTION_BLOCK
"""
BLOCKS = ITF + DRIVE.format("Slow", "0.5") + DRIVE.format("Fast", "1.0")


def program(body, extra=""):
    return BLOCKS + f"""PROGRAM PLC_PRG
VAR
    slow : FB_Slow; fast : FB_Fast; drive : I_Drive; other : I_Drive;
    r, r2 : REAL; ok, same, none : BOOL; i : INT; pick : BOOL; {extra}
END_VAR
{body}
END_PROGRAM"""


def run(body, cycles=1, extra=""):
    plc = VirtualPLC(program(body, extra), verbose=False)
    for _ in range(cycles):
        plc.scan()
    return plc


class Interfaces(unittest.TestCase):
    def rejects(self, source, message):
        with self.assertRaisesRegex(STCompileError, message):
            VirtualPLC(source, verbose=False)

    def test_same_code_drives_different_blocks(self):
        plc = run("IF pick THEN drive := fast; ELSE drive := slow; END_IF\n"
                  "ok := drive.Start(Limit := 80.0); r := drive.Speed; pick := TRUE;", 1)
        self.assertEqual((plc.get("ok"), plc.get("r")), (True, 40.0))
        plc.scan()
        self.assertEqual(plc.get("r"), 80.0)
        self.assertEqual(plc.state, "RUN", plc.fault)

    def test_property_set_get_and_instance_state(self):
        plc = run("slow.Speed := 900; r := slow.Speed; r2 := fast.Speed; slow(); ok := slow.Running;")
        self.assertEqual((plc.get("r"), plc.get("r2"), plc.get("ok")), (500.0, 0.0, True))

    def test_method_defaults_locals_and_return(self):
        plc = run("slow.Start(); slow.Start(10.0); ok := slow.Start(10.0); i := slow.Starts2;")
        self.assertEqual((plc.get("i"), plc.get("ok")), (3, False))

    def test_comparison(self):
        plc = run("none := drive = 0; drive := slow; other := slow; same := drive = other; ok := drive <> 0;")
        self.assertEqual((plc.get("none"), plc.get("same"), plc.get("ok")), (True, True, True))

    def test_interface_as_input_and_array(self):
        src = program("list[1] := slow; list[2] := fast;\nFOR i := 1 TO 2 DO total := total + Boost(list[i]); END_FOR",
                      "list : ARRAY[1..2] OF I_Drive; total : REAL;")
        src = src.replace("PROGRAM PLC_PRG", "FUNCTION Boost : REAL\nVAR_INPUT d : I_Drive; END_VAR\n"
                                             "d.Speed := d.Speed + 7.0; Boost := d.Speed;\nEND_FUNCTION\nPROGRAM PLC_PRG")
        plc = VirtualPLC(src, verbose=False)
        plc.scan()
        self.assertEqual(plc.get("total"), 14.0, plc.fault)

    def test_unassigned_interface_faults_with_its_line(self):
        plc = run("\nr := drive.Speed;")
        self.assertEqual(plc.state, "FAULT")
        self.assertIn("'drive' is not assigned", plc.fault["message"])
        self.assertEqual(plc.fault["st_text"], "r := drive.Speed;")

    def test_fault_inside_a_method_names_its_line(self):
        plc = VirtualPLC("FUNCTION_BLOCK F\nMETHOD M : INT\nVAR z : INT; END_VAR\nM := 1 / z;\nEND_METHOD\nEND_FUNCTION_BLOCK\n"
                         "PROGRAM P VAR f1 : F; i : INT; END_VAR i := f1.M(); END_PROGRAM", verbose=False)
        plc.scan()
        self.assertEqual(plc.fault["st_line"], 4)

    def test_members_before_the_code(self):
        plc = VirtualPLC("FUNCTION_BLOCK F\nVAR_OUTPUT q : INT; END_VAR\nMETHOD M : INT\nM := 5;\nEND_METHOD\nq := M();\n"
                         "END_FUNCTION_BLOCK\nPROGRAM P VAR a : F; i : INT; END_VAR a(q => i); END_PROGRAM", verbose=False)
        plc.scan()
        self.assertEqual(plc.get("i"), 5)

    def test_monitoring_hides_interface_variables(self):
        rows = {r["name"]: r["value"] for r in run("drive := slow;").variables()}
        self.assertEqual((rows["drive"], rows["other"]), ("<FB_SLOW>", "<not assigned>"))

    def test_missing_or_different_members(self):
        self.rejects(ITF + "FUNCTION_BLOCK F IMPLEMENTS I_Drive\nEND_FUNCTION_BLOCK\nPROGRAM P END_PROGRAM",
                     "must implement method 'Start'")
        self.rejects(program("").replace("METHOD Start : BOOL\nVAR_INPUT\n    Limit : REAL := 100.0;",
                                         "METHOD Start : BOOL\nVAR_INPUT\n    Limit : INT;"), "differs from interface")
        self.rejects(program("").replace("SET\n    actual := LIMIT(0.0, Speed, 500.0);\nEND_SET\n", ""), "needs a SET")
        self.rejects(ITF.replace("I_Drive", "I_X") + "FUNCTION_BLOCK F IMPLEMENTS Nope END_FUNCTION_BLOCK\n"
                     "PROGRAM P END_PROGRAM", "Unknown interface 'Nope'")

    def test_wrong_use(self):
        for body, message in (("slow.Starts2 := 1;", "has no SET"), ("slow.Secret();", "PRIVATE"),
                              ("drive := i;", "does not implement"), ("drive := edge;", "does not implement"),
                              ("drive.Stop();", "has no method 'Stop'"), ("r := drive.Power;", "has no property 'Power'"),
                              ("r := slow.actual;", "not an input/output"), ("ok := slow.Start(1.0, 2.0);", "Too many"),
                              ("FOR slow.Starts2 := 1 TO 2 DO ; END_FOR", "constant"),
                              ("edge(CLK := ok, Q => slow.Speed);", "cannot receive")):
            with self.subTest(body):
                self.rejects(program(body, "edge : R_TRIG;"), message)

    def test_syntax_messages(self):
        for text, message in (("PROGRAM P\nMETHOD M\nEND_METHOD\nEND_PROGRAM", "Use a FUNCTION_BLOCK"),
                              ("INTERFACE I\nMETHOD M\nx := 1;\nEND_METHOD\nEND_INTERFACE", "line 3: .*no code"),
                              ("INTERFACE I\nPROPERTY P : INT\nEND_PROPERTY\nEND_INTERFACE", "needs GET"),
                              ("FUNCTION_BLOCK F EXTENDS G\nEND_FUNCTION_BLOCK", "not supported")):
            with self.subTest(text), self.assertRaisesRegex(CellError, message):
                split_cell(text)


if __name__ == "__main__":
    unittest.main()

import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from plc_notebook.blocks import UserLibrary, uses_line
from plc_notebook.catalog import STATEMENTS, catalog
from plc_notebook.engine import VirtualPLC, compile_st, lex
from plc_notebook.engine.library import BUILTINS, OPERATORS, STD_FBS, TYPED_COUNTERS
from plc_notebook.librarian import _NO_CODE, Librarian, from_js, to_js
from plc_notebook.project import CellError, Project, split_cell

MOTOR = """// Motor with a start delay
// Second line
FUNCTION_BLOCK FB_Motor
VAR_INPUT
    Enable : BOOL;   // Motor may run
    Delay  : TIME;
END_VAR
VAR_OUTPUT
    Running : BOOL;  (* Contactor *)
END_VAR
VAR
    t : TON;
END_VAR
t(IN := Enable, PT := Delay);
Running := t.Q;
END_FUNCTION_BLOCK"""
MAIN = "PROGRAM PLC_PRG\nVAR\n    m : FB_Motor;\nEND_VAR\nm(Enable := TRUE, Delay := T#0s);\nEND_PROGRAM"


def notebook(*sources):
    return [dict(code=not s.startswith("#"), source=s) for s in sources]


class WithFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "plc-library"
        self.lib = UserLibrary(self.folder)
        self.desk = Librarian(self.folder)

    def project(self, *cells):
        p = Project("Test", self.lib)
        for i, c in enumerate(cells):
            p.update(split_cell(c)[0], str(i), f"In [{i + 1}]")
        return p

    def ask(self, op, **args):
        r = self.desk.handle(dict(args, op=op))
        if not r["ok"]:
            raise CellError(r["error"])
        return r["result"]


class Versions(WithFolder):
    def test_a_notebook_keeps_its_version(self):
        self.assertEqual(self.lib.save(MOTOR, {}), [("FB_Motor", 1, True)])
        self.assertEqual(self.lib.save(MOTOR, {}), [("FB_Motor", 1, False)])
        self.assertEqual(self.lib.save(MOTOR.replace("t.Q", "NOT t.Q"), {}), [("FB_Motor", 2, True)])
        for version, result in ((1, True), (2, False)):
            source, _, _ = self.project(f"USES FB_Motor V{version};", MAIN).build()
            plc = VirtualPLC(source, verbose=False)
            plc.scan()
            plc.scan()
            self.assertIs(plc.get("m.Running"), result)

    def test_own_declaration_has_priority(self):
        self.lib.save(MOTOR, {})
        source, _, _ = self.project("USES FB_Motor V1;", MOTOR.replace("t.Q", "NOT t.Q"), MAIN).build()
        self.assertEqual(source.count("END_FUNCTION_BLOCK"), 1)
        self.assertIn("NOT t.Q", source)

    def test_messages(self):
        with self.assertRaisesRegex(CellError, "Unknown type 'FB_MOTOR'"):
            self.project(MAIN).build()
        self.lib.save(MOTOR, {})
        with self.assertRaisesRegex(CellError, r"USES FB_Motor V1;"):
            self.project(MAIN).build()
        with self.assertRaisesRegex(CellError, "no V7 of FB_Motor.*Available: V1"):
            self.project("USES FB_Motor V7;", MAIN).build()
        with self.assertRaisesRegex(CellError, "no 'FB_Pump' in your library"):
            self.project("USES FB_Pump V1;", MAIN).build()
        for bad, message in (("USES FB_Motor;", "Say which version"), ("USES FB_Motor V1", "Expected ';'"),
                             ("USES FB_Motor V0;", "Say which version")):
            with self.assertRaisesRegex(CellError, message):
                split_cell(bad)

    def test_each_pin_is_replaced_by_itself(self):
        p = self.project("USES FB_A V1, FB_B V1;")
        p.update(split_cell("USES FB_A V2;")[0], "x", "In [9]")
        self.assertEqual(p.uses, {"FB_A": 2, "FB_B": 1})

    def test_a_file_with_an_error_is_shown_and_named(self):
        self.lib.save(MOTOR, {})
        (self.folder / "FB_Motor" / "V2.st").write_text(MOTOR.replace("t.Q", "t.X"), encoding="utf-8")
        (self.folder / "FB_Motor" / "V3.st").write_text("nonsense (", encoding="utf-8")
        with self.assertRaisesRegex(CellError, "Library FB_Motor V2, line 15: 'X' is not"):
            self.project("USES FB_Motor V2;", MAIN).build()
        with self.assertRaisesRegex(CellError, "Library FB_Motor V3"):
            self.project("USES FB_Motor V3;", MAIN).build()
        self.assertIn("error", self.ask("list")["user"][0])


class Dependencies(WithFolder):
    VALVE = "FUNCTION_BLOCK FB_Valve\nVAR_INPUT Open : BOOL; END_VAR\nVAR_OUTPUT IsOpen : BOOL; END_VAR\nIsOpen := Open;\n" \
            "END_FUNCTION_BLOCK"
    TANK = "FUNCTION_BLOCK FB_Tank\nVAR v : FB_Valve; END_VAR\nv(Open := TRUE);\nEND_FUNCTION_BLOCK"
    USER = "PROGRAM PLC_PRG VAR t : FB_Tank; END_VAR t(); END_PROGRAM"

    def test_needed_blocks_come_along_in_the_right_version(self):
        self.lib.save(self.VALVE, {})
        self.lib.save(self.TANK, {})
        self.assertTrue(self.lib.source("FB_Tank", 1).startswith("USES FB_Valve V1;"))
        self.lib.save(self.VALVE.replace(":= Open", ":= NOT Open"), {})
        source, _, _ = self.project("USES FB_Tank V1;", self.USER).build()
        self.assertIn("IsOpen := Open", source)
        # the notebook's own choice wins
        source, _, _ = self.project("USES FB_Tank V1, FB_Valve V2;", self.USER).build()
        self.assertIn("IsOpen := NOT Open", source)

    def test_cell_with_several_blocks(self):
        both = self.VALVE + "\n" + self.TANK + "\n" + self.USER
        self.assertEqual(self.lib.save(both, {}), [("FB_Valve", 1, True), ("FB_Tank", 1, True)])
        self.assertEqual(self.lib.save(both, {}), [("FB_Valve", 1, False), ("FB_Tank", 1, False)])
        # the tank is not changed itself, but gets a version that uses the new valve
        changed = both.replace("IsOpen := Open", "IsOpen := NOT Open")
        self.assertEqual(self.lib.save(changed, {}), [("FB_Valve", 2, True), ("FB_Tank", 2, True)])
        self.assertIn("USES FB_Valve V2;", self.lib.source("FB_Tank", 2))

    def test_interface_and_enumeration(self):
        cell = ("TYPE E_Mode : (Off, Slow, Fast); END_TYPE\nINTERFACE I_Drive\nMETHOD Go : BOOL\nEND_METHOD\nEND_INTERFACE\n"
                "FUNCTION_BLOCK FB_Drive IMPLEMENTS I_Drive\nVAR_INPUT Mode : E_Mode; END_VAR\nMETHOD Go : BOOL\n"
                "Go := Mode = Fast;\nEND_METHOD\nEND_FUNCTION_BLOCK\n"
                "FUNCTION F_Twice : REAL\nVAR_INPUT Value : REAL; END_VAR\nF_Twice := 2.0 * Value;\nEND_FUNCTION")
        self.lib.save(cell, {})
        info = {b["name"]: b for b in self.ask("list")["user"]}
        self.assertEqual(info["E_Mode"]["members"], ["Off", "Slow", "Fast"])
        self.assertEqual(info["I_Drive"]["members"], ["Go"])
        self.assertEqual(info["F_Twice"]["result"], "REAL")
        self.assertEqual(info["FB_Drive"]["inputs"], [dict(name="Mode", type="E_Mode", text="")])
        self.assertEqual(info["FB_Drive"]["needs"], ["E_Mode V1", "I_Drive V1"])

    def test_nothing_is_saved_if_the_block_cannot_stand_alone(self):
        with self.assertRaisesRegex(CellError, "Not saved.*\n(.*\n)*.*FB_VALVE"):
            self.lib.save(self.TANK, {})
        self.assertFalse(self.folder.exists())
        with self.assertRaisesRegex(CellError, "no FUNCTION_BLOCK"):
            self.lib.save(self.USER, {})


class Manage(WithFolder):
    def test_describe(self):
        self.lib.save(MOTOR, {})
        b = self.ask("list")["user"][0]
        self.assertEqual((b["name"], b["version"], b["kind"]), ("FB_Motor", 1, "FUNCTION_BLOCK"))
        self.assertEqual(b["description"], "Motor with a start delay\nSecond line")
        self.assertEqual(b["inputs"][0], dict(name="Enable", type="BOOL", text="Motor may run"))
        self.assertEqual(b["outputs"], [dict(name="Running", type="BOOL", text="Contactor")])
        self.assertEqual(b["source"], MOTOR)

    def test_copy_rename_delete(self):
        self.lib.save(MOTOR, {})
        self.lib.save(MOTOR.replace("t.Q", "NOT t.Q"), {})
        self.lib.copy("fb_motor", 1, "FB_Pump")
        self.assertIn("FUNCTION_BLOCK FB_Pump", self.lib.source("FB_Pump", 1))
        self.assertNotIn("NOT", self.lib.source("FB_Pump", 1))
        self.lib.save("FUNCTION_BLOCK FB_Line\nVAR a : FB_Motor; END_VAR\na();\nEND_FUNCTION_BLOCK", {})
        with self.assertRaisesRegex(CellError, "used by FB_Line"):
            self.lib.delete("FB_Motor")
        self.lib.rename("FB_Motor", "FB_Drive")
        self.assertEqual(self.lib.names(), ["FB_Drive", "FB_Line", "FB_Pump"])
        self.assertEqual(list(self.lib.versions("FB_Drive")), [1, 2])
        self.assertTrue(self.lib.source("FB_Line", 1).startswith("USES FB_Drive V2;"))
        self.lib.load("FB_Drive", 1)
        self.lib.rename("FB_Drive", "fb_drive")      # only the spelling
        self.assertEqual(self.lib.names()[0], "fb_drive")
        self.lib.delete("FB_Line")
        self.lib.delete("fb_drive")
        self.assertEqual(self.lib.names(), ["FB_Pump"])

    def test_files_of_others_are_kept(self):
        self.lib.save(MOTOR, {})
        (self.folder / "FB_Motor" / "notes.txt").write_text("mine")
        self.lib.delete("FB_Motor")
        self.assertEqual((self.lib.names(), (self.folder / "FB_Motor" / "notes.txt").read_text()), ([], "mine"))

    def test_bad_names(self):
        self.lib.save(MOTOR, {})
        for bad in ("", "../x", "a b", "TON", "IF", "CON", "com1", "1st", "Motör", "FB_Motor", "LIMIT"):
            with self.subTest(bad), self.assertRaises(CellError):
                self.lib.copy("FB_Motor", 1, bad)
        with self.assertRaisesRegex(CellError, "already used inside"):
            self.lib.rename("FB_Motor", "Enable")
        for name in ("..", "../plc-library", "nope"):
            self.assertFalse(self.desk.handle(dict(op="delete", name=name))["ok"])
        self.assertEqual(self.lib.names(), ["FB_Motor"])


class Catalog(unittest.TestCase):
    def test_complete_and_every_example_runs(self):
        blocks = [b for part in catalog().values() for b in part]
        names = {b["name"].upper() for b in blocks}
        self.assertEqual(names - {"INT_TO_REAL"}, set(STD_FBS) - set(TYPED_COUNTERS) | set(BUILTINS) - set(OPERATORS))
        for b in blocks:
            with self.subTest(b["name"]):
                plc = VirtualPLC(b["example"], verbose=False)
                for _ in range(20):
                    plc.scan()
                self.assertEqual(plc.state, "RUN", plc.fault)
                self.assertTrue(all(p["text"] for p in b["inputs"] + b["outputs"]))
                if b["kind"] == "FUNCTION":          # the pins are those of the call
                    self.assertEqual(b["call"], f"{b['name']}({', '.join(p['name'] for p in b['inputs'])})")
                    self.assertTrue(b["result"])
                else:
                    self.assertTrue(b["inputs"] and b["outputs"] or b["name"] in ("MC_CAM_REF",))


class Insert(WithFolder):
    def apply(self, cells, reply):
        """What the sidebar does with an answer."""
        out = [c["source"] for c in cells]
        for c in reply["cells"]:
            out[c["index"]] = c["source"]
        for a in reversed(reply["added"]):
            out.insert(a["at"], a["source"])
        return out

    def insert(self, name, cells, active=0, cursor=0, section="standard", version=None, selected=None):
        cells = notebook(*cells)
        r = self.ask("insert", name=name, section=section, version=version, cells=cells, active=active, cursor=cursor,
                     selected=selected)
        out = self.apply(cells, r)
        for a, b in r["ranges"]:
            text = out[r["focus"]]
            self.assertRegex(text[from_js(text, a):from_js(text, b)], r"^\w+$")
        return out, r

    def test_every_block_into_an_empty_notebook(self):
        for section, blocks in catalog().items():
            for b in blocks:
                if b["kind"] == "FUNCTION_BLOCK":
                    with self.subTest(b["name"]):
                        out, _ = self.insert(b["name"], [""], section=section)
                        self.assertEqual(len(out), 1)
                        plc = VirtualPLC(out[0], verbose=False)
                        plc.scan()
                        self.assertEqual(plc.state, "RUN", plc.fault)

    def test_result_is_neat(self):
        out, r = self.insert("TON", [""])
        self.assertEqual(out[0], "PROGRAM PLC_PRG\nVAR\n    s_fbTimer : TON;\nEND_VAR\n\ns_fbTimer(IN := FALSE, PT := T#1s);\n\n"
                                 "END_PROGRAM")
        self.assertEqual(len(r["ranges"]), 2)
        out, _ = self.insert("TON", out, cursor=len(out[0]))
        self.assertIn("    s_fbTimer : TON;\n    s_fbTimer2 : TON;\nEND_VAR", out[0])
        self.assertIn("PT := T#1s);\ns_fbTimer2(IN", out[0])

    def test_place_and_existing_axis(self):
        text = ("PROGRAM P\nVAR\n    X : AXIS_REF;\n    a : BOOL;\nEND_VAR\nIF a THEN  // 😀 go\n    a := FALSE;\nEND_IF;\n"
                "power(Axis := X,\n    Enable := TRUE);\nEND_PROGRAM")
        text = text.replace("a : BOOL;", "a : BOOL;\n    power : MC_Power;")
        out, _ = self.insert("MC_Halt", [text], cursor=to_js(text, text.index("go") + 1), section="plcopen")
        self.assertIn("go\n    s_fbHalt(Axis := X, Execute := FALSE);\n    a := FALSE;", out[0])
        compile_st(out[0])
        out, _ = self.insert("MC_Halt", [text], cursor=to_js(text, text.index("Axis := X")), section="plcopen")
        self.assertIn("Enable := TRUE);\ns_fbHalt(Axis := X", out[0])
        out, _ = self.insert("MC_GearIn", [text], cursor=0, section="plcopen")
        self.assertIn("    s_fbAxis : AXIS_REF;\n", out[0])
        self.assertIn("Master := X, Slave := s_fbAxis", out[0].replace(",\n    ", ", "))
        compile_st(out[0])

    def test_awkward_programs(self):
        for text in ("PROGRAM P END_PROGRAM", "PROGRAM P VAR a : BOOL; END_VAR a := TRUE; END_PROGRAM",
                     "PROGRAM P\n// only a comment\nEND_PROGRAM", "PROGRAM P\nVAR CONSTANT\n c : INT := 1;\nEND_VAR\nEND_PROGRAM",
                     "PROGRAM P VAR a : BOOL; END_VAR (* two\nlines *) a := TRUE; (* two\nlines *) END_PROGRAM",
                     "PROGRAM P\nVAR\n timer, Timer2 AT %IX0.0 : BOOL;\nEND_VAR\nCASE 1 OF\n1: timer := TRUE;\nEND_CASE\nEND_PROGRAM",
                     "FUNCTION_BLOCK F IMPLEMENTS I\nMETHOD M : BOOL\nVAR x : BOOL; END_VAR\nM := x;\nEND_METHOD\nEND_FUNCTION_BLOCK\n"
                     "INTERFACE I METHOD M : BOOL END_METHOD END_INTERFACE PROGRAM P END_PROGRAM"):
            for cursor in range(0, len(text) + 1, 3):
                if text.startswith("FUNCTION_BLOCK") and cursor > text.index("END_FUNCTION_BLOCK"):
                    continue
                with self.subTest(text, cursor=cursor):
                    out, _ = self.insert("TON", [text], cursor=cursor)
                    compile_st(out[0])

    def test_needs_a_program(self):
        with self.assertRaisesRegex(CellError, "Click into the code of a PROGRAM"):
            self.insert("TON", ["RUN;", "PROGRAM P\nEND_PROGRAM"])
        out, r = self.insert("TON", ["# Title"])
        self.assertEqual((len(out), r["focus"]), (2, 1))

    def test_function(self):
        text = "PROGRAM P VAR r : REAL; END_VAR r := ; END_PROGRAM"
        out, _ = self.insert("LIMIT", [text], cursor=text.index(" ; END_P") + 1)
        self.assertIn("r := LIMIT(MN, IN, MX); END", out[0])
        # no value is missing there: a statement of its own
        for cursor in (0, text.index("VAR") + 1, len(text)):
            out, _ = self.insert("LIMIT", [text.replace(":= ;", ":= 1.0;")], cursor=cursor)
            self.assertIn("r := 1.0;\nresult := LIMIT(MN, IN, MX);\n END_PROGRAM", out[0])
        self.assertIn("result := TIME();", self.insert("TIME", [""])[0][0])

    def test_function_takes_the_place_of_a_value(self):
        for text, want in (("a := |;", "a := LIMIT(MN, IN, MX);"), ("a :=|;", "a := LIMIT(MN, IN, MX);"),
                           ("a := b + |;", "a := b + LIMIT(MN, IN, MX);"), ("IF | THEN\nEND_IF;", "IF LIMIT(MN, IN, MX) THEN"),
                           ("IF [condition] THEN\nEND_IF;", "IF LIMIT(MN, IN, MX) THEN"),
                           ("a := ABS([X]);", "a := ABS(LIMIT(MN, IN, MX));"),
                           ("a := con|dition;", "a := condition;\nresult := LIMIT"), ("[timer](IN := b);", "timer(IN := b);\nresult := LIMIT"),
                           ("// a |word\na := 1;", "// a word\nresult := LIMIT(MN, IN, MX);\na := 1;"),
                           ("a := '|x';", "a := 'x';\nresult := LIMIT"), ("[a] := 1;", "a := 1;\nresult := LIMIT")):
            with self.subTest(text):
                text = f"PROGRAM P\n{text}\nEND_PROGRAM"
                selected = None
                if "[" in text:
                    selected = [text.index("["), text.index("]") - 1]
                plain = text.replace("[", "").replace("]", "").replace("|", "")
                out, _ = self.insert("LIMIT", [plain], cursor=selected[1] if selected else text.index("|"), selected=selected)
                self.assertIn(want, out[0])

    def test_block_in_a_function_and_in_a_method(self):
        text = ("FUNCTION F : INT\nVAR_INPUT\n    x : BOOL;\nEND_VAR\nVAR\n    \nEND_VAR\n|\nF := counter.CV;\nEND_FUNCTION\n"
                "PROGRAM P\nVAR\n    n : INT; b : BOOL;\nEND_VAR\nb := NOT b;\nn := F(b);\nEND_PROGRAM").replace("counter.CV", "0")
        out, _ = self.insert("CTU", [text.replace("|", "")], cursor=text.index("|"))
        self.assertIn("VAR_STAT\n    s_fbCounter : CTU;\nEND_VAR\ns_fbCounter(", out[0])
        plc = VirtualPLC(out[0].replace("CU := FALSE", "CU := x").replace("F := 0", "F := s_fbCounter.CV"), verbose=False)
        for _ in range(6):
            plc.scan()
        self.assertEqual(plc["P.n"], 3)                                  # it remembers between the calls
        plc.reset()
        self.assertEqual(plc.scan() and plc["P.n"] or plc["P.n"], 1)     # and forgets with RESET
        text = ("FUNCTION_BLOCK F\nVAR\n\nEND_VAR\nMETHOD M : BOOL\nM := TRUE;|\nEND_METHOD\nEND_FUNCTION_BLOCK\nPROGRAM P\nEND_PROGRAM")
        out, _ = self.insert("TON", [text.replace("|", "")], cursor=text.index("|"))
        self.assertIn("F\nVAR\n    s_fbTimer : TON;\nEND_VAR\nMETHOD", out[0])
        self.assertIn("M := TRUE;\ns_fbTimer(IN := FALSE, PT := T#1s);\nEND_METHOD", out[0])
        compile_st(out[0])

    def test_names_in_a_configuration_are_no_programs(self):
        text = ("CONFIGURATION C\n  RESOURCE R ON VirtualPLC\n    TASK T1 (INTERVAL := T#10ms, PRIORITY := 1);\n"
                "    PROGRAM Main WITH T1 : P;\n  END_RESOURCE\nEND_CONFIGURATION\n\n")
        code = "PROGRAM P\nVAR\n    a : BOOL;\nEND_VAR\na := TRUE;\nEND_PROGRAM"
        for cursor in range(len(text + code) + 1):
            out, _ = self.insert("TON", [text + code], cursor=cursor)
            self.assertTrue(out[0].startswith(text), out[0])
            compile_st(out[0][len(text):])

    def test_says_what_is_missing(self):
        for text, missing in (("PROGRAM P\nx := 1;", "END_PROGRAM"), ("FUNCTION F : INT\n\nPROGRAM P\nEND_PROGRAM", "END_FUNCTION"),
                              ("PROGRAM A\n\nPROGRAM P\nEND_PROGRAM", "END_PROGRAM")):
            with self.subTest(text), self.assertRaisesRegex(CellError, missing + " is missing"):
                self.insert("TON", [text], cursor=10)
        with self.assertRaisesRegex(CellError, "INTERFACE has no code"):
            self.insert("TON", ["INTERFACE I\nMETHOD M : BOOL\nEND_METHOD\nEND_INTERFACE\nPROGRAM P\nEND_PROGRAM"], cursor=15)

    def test_every_element_at_every_place(self):
        """The result can be loaded, the old code is still there in the same order, and the comments are whole."""
        samples = [
            "PROGRAM P\nVAR\n    a : BOOL;  // one\n    \nEND_VAR\n// two\n\n(* three\n\nlines *)\nIF a THEN  (* four *)\n    // five\n\n"
            "    a := FALSE;\nELSE\n    ;\nEND_IF\n\n// six\nEND_PROGRAM\n",
            "FUNCTION F : REAL\nVAR_INPUT\n    Value : REAL;\nEND_VAR\nVAR\n    \nEND_VAR\n\nREPEAT\n    // once\nUNTIL TRUE\nEND_REPEAT;\n"
            "F := Value * (1.0 + 2.0);\n\n\nEND_FUNCTION\n\nPROGRAM P VAR r : REAL; END_VAR r := F(Value := 1.0); END_PROGRAM",
            "FUNCTION_BLOCK B\nVAR\n    x : REAL; s : STRING := '(* no // comment';\nEND_VAR\n\nMETHOD PUBLIC M : BOOL\nVAR_INPUT\n    y : REAL;\n"
            "END_VAR\n\nM := y > x;\nEND_METHOD\n\nPROPERTY Q : REAL\nGET\n    Q := x;\nEND_GET\nSET\n    x := Q;\nEND_SET\nEND_PROPERTY\n\n"
            "// code\nx := 1.0;\nEND_FUNCTION_BLOCK\n\nPROGRAM P\nVAR\n    b : B;\nEND_VAR\nb();\nb.Q := 2.0;\nEND_PROGRAM"]

        def words_of(text):
            return [t.text for t in lex(text)]

        def comments(text):
            return [m[1] for m in _NO_CODE.finditer(text) if m[1]]

        elements = [("insert", dict(name=n, section=s, version=None)) for s, n in
                    (("standard", "TON"), ("plcopen", "MC_Halt"), ("standard", "LIMIT"))] + [("statement", dict(statement=i)) for i in ("if", "for")]
        for n, text in enumerate(samples):
            compile_st(text)
            old, notes = words_of(text)[:-1], comments(text)
            for op, args in elements:
                for cursor in range(len(text) + 1):
                    with self.subTest(sample=n, args=args, cursor=cursor, before=text[max(0, cursor - 20):cursor]):
                        cells = notebook(text)
                        out = self.apply(cells, self.ask(op, cells=cells, active=0, cursor=cursor, **args))
                        self.assertEqual(len(out), 1)
                        rest = iter(words_of(out[0]))
                        self.assertTrue(all(w in rest for w in old), out[0])
                        left = iter(comments(out[0]))
                        self.assertTrue(all(c in left for c in notes), out[0])
                        ready = out[0].replace("condition", "(1 = 2)").replace("result := LIMIT(MN, IN, MX)", ";")
                        compile_st(ready.replace("LIMIT(MN, IN, MX)", "1.0"))

    def test_user_block_brings_its_version(self):
        self.lib.save(MOTOR, {})
        self.lib.save(MOTOR.replace("t.Q", "NOT t.Q"), {})
        prog = "PROGRAM P\nEND_PROGRAM"
        out, r = self.insert("FB_Motor", ["# Title", prog], 1, 10, "user", 1)
        self.assertEqual((out[:2], r["focus"]), (["# Title", "USES FB_Motor V1;"], 2))
        self.project(*out[1:]).build()
        out, _ = self.insert("FB_Motor", out, 2, 10, "user", 2)
        self.assertEqual((len(out), out[1]), (3, "USES FB_Motor V2;"))
        self.assertIn("fbMotor2(Enable := FALSE, Delay := T#1s);", out[2])
        out, r = self.insert("FB_Motor", ["USES FB_Other V3;\n" + prog], 0, 25, "user", 1)
        self.assertTrue(out[0].startswith("USES FB_Other V3, FB_Motor V1;\nPROGRAM"))
        out, _ = self.insert("FB_Motor", [prog], 0, 10, "user", None)      # no version: the newest
        self.assertEqual(out[0], "USES FB_Motor V2;")
        out, r = self.insert("FB_Motor", [""], 0, 0, "user", 1)
        self.assertEqual((len(out), r["focus"]), (2, 1))

    def test_edit_and_use(self):
        self.lib.save(Dependencies.VALVE + "\n" + Dependencies.TANK, {})
        cells = notebook("PROGRAM P\nEND_PROGRAM", "RUN;")
        out = self.apply(cells, self.ask("edit", name="FB_Tank", version=1, cells=cells, active=0))
        self.assertEqual(out[0], uses_line([("FB_Valve", 1)]))
        self.assertEqual(out[2], Dependencies.TANK)
        r = self.ask("save", cells=notebook(*out[:2], out[2].replace("TRUE", "FALSE")), active=2)
        self.assertEqual(r["message"], "Saved FB_Tank V2")
        cells = notebook("USES FB_Tank V1, FB_Valve V1;")
        out = self.apply(cells, self.ask("use", name="FB_Tank", version=2, cells=cells, active=0))
        self.assertEqual(out, ["USES FB_Tank V2, FB_Valve V1;"])


class Statements(WithFolder):
    """apply() comes from Insert, without running its tests again."""
    apply = Insert.apply

    def put(self, id_, text, cursor=None):
        """cursor: a place in text, or marked with | in text"""
        if cursor is None:
            cursor = text.index("|")
            text = text.replace("|", "")
        cells = notebook(text)
        r = self.ask("statement", statement=id_, cells=cells, active=0, cursor=to_js(text, cursor))
        out = self.apply(cells, r)[r["focus"]]
        self.chosen = [out[from_js(out, a):from_js(out, b)] for a, b in r["ranges"]]
        return out

    def ready(self, out):
        """As after typing over the selected words."""
        return out.replace("condition", "(1 = 1)" if "REPEAT" in out else "(1 = 2)").replace("number", "4")

    def test_every_statement_everywhere(self):
        text = ("INTERFACE I_A\nMETHOD M : BOOL\nEND_METHOD\nEND_INTERFACE\n"
                "FUNCTION F : STRING[10]\nF := 'a';\nEND_FUNCTION\n"
                "FUNCTION_BLOCK FB IMPLEMENTS I_A\nVAR\n    x : REAL;\nEND_VAR\nMETHOD PUBLIC M : BOOL\n\nM := TRUE;\nEND_METHOD\n"
                "PROPERTY P : REAL\nGET\nP := x;\nEND_GET\nSET\nx := P;\nEND_SET\nEND_PROPERTY\nx := 1.0;\nEND_FUNCTION_BLOCK\n"
                "PROGRAM Main\nVAR\n    f1 : FB; a : BOOL;\nEND_VAR\nf1();\nIF a THEN  // go\n\n    a := FALSE;\nEND_IF\n"
                "CASE 1 OF\n    1: a := a;\nEND_CASE\nEND_PROGRAM")
        for id_ in STATEMENTS:
            for cursor in range(text.index("FUNCTION F"), len(text) + 1, 2):
                with self.subTest(id_, cursor=cursor):
                    plc = VirtualPLC(self.ready(self.put(id_, text, cursor)), verbose=False)
                    plc.scan()
                    self.assertEqual(plc.state, "RUN", plc.fault)

    def test_empty_line_and_indentation(self):
        out = self.put("if", "PROGRAM P\nVAR\n    a : BOOL;\nEND_VAR\nIF a THEN\n|\nEND_IF;\nEND_PROGRAM")
        self.assertIn("IF a THEN\n    IF condition THEN\n        // when TRUE\n    END_IF;\nEND_IF;", out)
        self.assertEqual(self.chosen, ["condition"])
        out = self.put("case", "PROGRAM P\n\n  |\n\nEND_PROGRAM")
        self.assertTrue(out.startswith("PROGRAM P\n\n  CASE number OF\n      0:"), out)
        out = self.put("while", "PROGRAM P\nVAR a : BOOL; END_VAR\na := |a\n    AND a;\na := a;\nEND_PROGRAM")
        self.assertIn("    AND a;\nWHILE condition DO", out)

        out = self.put("if", "PROGRAM P\nCASE 1 OF\n    0:|\n        ;\nEND_CASE;\nEND_PROGRAM")
        self.assertIn("    0:\n        IF condition THEN\n            // when TRUE\n        END_IF;\n        ;", out)

    def test_loop_variable(self):
        out = self.put("for", "PROGRAM P\n|\nEND_PROGRAM")
        self.assertEqual(out, "PROGRAM P\nVAR_TEMP\n    t_nIndex : INT;\nEND_VAR\nFOR t_nIndex := 1 TO 10 DO\n    // runs 10 times in one cycle\n"
                              "END_FOR;\nEND_PROGRAM")
        self.assertEqual(self.chosen, ["t_nIndex", "t_nIndex"])
        out = self.put("for", out.replace("END_FOR;", "END_FOR;|"))         # below the loop: the same variable
        self.assertEqual((out.count("FOR t_nIndex :="), out.count(": INT;"), self.chosen), (2, 1, ["10"]))
        out = self.put("for", out.replace("one cycle", "one cycle|", 1))    # inside a loop: another one
        self.assertIn("    t_nIndex2 : INT;", out)
        self.assertIn("    FOR t_nIndex2 := 1 TO 10 DO", out)
        compile_st(out)
        self.assertEqual(self.put("for", "", 0).split("\nFOR ")[0].strip(), "PROGRAM PLC_PRG\nVAR_TEMP\n    t_nIndex : INT;\nEND_VAR")     # no empty VAR

    def test_without_a_place(self):
        self.assertIn("PROGRAM PLC_PRG", self.put("if", "", 0))
        with self.assertRaisesRegex(CellError, "Click into the code"):
            cells = notebook("RUN;", "PROGRAM P\nEND_PROGRAM")
            self.ask("statement", statement="if", cells=cells, active=0, cursor=0)

    def test_there_is_always_an_answer(self):
        self.assertIn("Internal error", self.desk.handle(dict(op="statement"))["error"])

    def test_menu_keys_are_unique(self):
        keys = [label.split("&")[1][0] for label, _ in STATEMENTS.values()]
        self.assertEqual(len(set(keys)), len(keys))


if __name__ == "__main__":
    unittest.main()

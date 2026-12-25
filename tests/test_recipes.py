import json
import tempfile
import unittest
from pathlib import Path

import helpers
from plc_notebook.engine import VirtualPLC
from plc_notebook.engine.library import _conv
from plc_notebook.librarian import Librarian
from plc_notebook.project import CellError, Project, split_cell
from plc_notebook.recipe_book import RecipeBook
from plc_notebook.recipes import meaning
from plc_notebook.runtime import Runtime, RuntimeFault, literal, parse_value

PROGRAM = """TYPE E_Cap : (Screw, Pump); END_TYPE
VAR_GLOBAL Shift : INT := 3; Total : INT; END_VAR
PROGRAM P
VAR
    Volume : REAL := 100.5; Settle : TIME := T#1s500ms; Name : STRING := 'it$'s'; Cap : E_Cap := E_Cap.Pump;
    Slot : ARRAY[1..2] OF LREAL := [1.0, 2.0]; Seen : ARRAY[1..2] OF INT;
    n, i : INT; Start AT %IX0.0 : BOOL; t : TON; left : TIME;
END_VAR
VAR CONSTANT Limit : INT := 1; END_VAR
n := n + 1; Total := n; Seen[1] := 2;
t(IN := Start, PT := Settle, ET => left);
FOR i := 1 TO 2 DO ; END_FOR
END_PROGRAM"""
A = "// Thick\n// product\nRECIPE Shampoo\n  Volume := 500.0;   // ml\n  Settle := T#2s;    (* foam *)\n  Cap := E_Cap.Screw;\nEND_RECIPE"


class Language(unittest.TestCase):
    def test_values_and_comments(self):
        chunks, commands = split_cell(A + "\nLOAD Shampoo;\nLOAD Shampoo V12;")
        items = chunks[0].recipe.items
        self.assertEqual([(i.path, i.value, i.text) for i in items],
                         [("Volume", "500.0", "ml"), ("Settle", "T#2s", "foam"), ("Cap", "E_Cap.Screw", "")])
        self.assertEqual([c.args for c in commands], [["Shampoo", None], ["Shampoo", 12]])
        one = split_cell("RECIPE A a[-1] := -5; b.c := 'x;y'; d := 16#FF; END_RECIPE")[0][0].recipe
        self.assertEqual(one.writes(), [["a[-1]", "-5"], ["b.c", "'x;y'"], ["d", "16#FF"]])

    def test_the_words_stay_free_for_variables(self):
        _, commands = split_cell("Recipe := 1;\nLoad := TRUE;\nload.x := 2;")
        self.assertEqual([c.name for c in commands], ["WRITE"] * 3)

    def test_messages(self):
        for text, message in (("RECIPE A\nx := 1;", "line 1: RECIPE has no END_RECIPE"), ("RECIPE A END_RECIPE", "is empty"),
                              ("RECIPE A\nx := 1;\nX := 2;\nEND_RECIPE", "line 3: X is already"),
                              ("RECIPE A\nx := 1 + 2;\nEND_RECIPE", "only fixed values"), ("RECIPE A\nx := y();\nEND_RECIPE", "only fixed values"),
                              ("RECIPE A\nx := ;\nEND_RECIPE", "needs a value"), ("RECIPE A\nx := -T#1s;\nEND_RECIPE", "needs a value"),
                              ("RECIPE A\nx 1;\nEND_RECIPE", "Expected ':='"), ("RECIPE A\n%QX0.0 := TRUE;\nEND_RECIPE", "holds lines such as"),
                              ("RECIPE A x := 1\nEND_RECIPE", "Expected ';'"), ("RECIPE IF x := 1; END_RECIPE", "needs a name"),
                              ("RECIPE A x := 1; END_RECIPE RECIPE a x := 1; END_RECIPE", "two recipes"),
                              ("LOAD;", "LOAD takes a recipe"), ("LOAD A 2;", "LOAD takes a recipe"), ("LOAD A V0;", "LOAD takes a recipe")):
            with self.subTest(text), self.assertRaisesRegex(CellError, message):
                split_cell(text)

    def test_a_recipe_is_no_part_of_the_program(self):
        p = Project("T")
        p.update(split_cell(PROGRAM)[0], "1", "In [1]")
        before = p.build()[0]
        p.update(split_cell(A)[0], "2", "In [2]")
        self.assertEqual(p.build()[0], before)
        self.assertEqual(list(p.recipes), ["SHAMPOO"])
        self.assertEqual(p.update(split_cell(A)[0], "3", "In [3]"), ["SHAMPOO"])

    def test_same_meaning(self):
        self.assertEqual(meaning("200.0"), meaning("200.00"))
        self.assertEqual(meaning("T#1s"), meaning("t#1000ms"))
        self.assertNotEqual(meaning("'a'"), meaning("'A'"))


class InThePlc(unittest.TestCase):
    def setUp(self):
        self.rt = Runtime()
        self.ask("download", source=PROGRAM, origins=[], cycle_ms=10, program="P")
        self.ask("control", action="stop")

    def ask(self, op, **args):
        return self.rt.handle(dict(args, op=op, name="Filler"), "test")

    def test_all_or_nothing_in_the_same_cycle(self):
        cycles = self.ask("read", paths=[])["cycles"]
        with self.assertRaises(RuntimeFault) as e:
            self.ask("write", items=[["Volume", "5.0"], ["Nope", "1"], ["n", "99999"], ["Limit", "2"]])
        for part in ("No variable 'Nope'", "n: 99999 is outside the INT range", "Limit is a CONSTANT"):
            self.assertIn(part, str(e.exception))
        self.assertEqual(self.ask("read", paths=["Volume"])["variables"][0]["value"], "100.5")
        self.ask("write", items=split_cell(A)[0][0].recipe.writes())
        got = self.ask("read", paths=["Volume", "Settle", "Cap"])
        self.assertEqual([v["value"] for v in got["variables"]], ["500", "T#2s", "SCREW (0)"])
        self.assertEqual(got["cycles"], cycles)

    def test_settings_are_what_the_program_only_reads(self):
        rows = self.ask("setpoints")["rows"]
        self.assertEqual(rows, [["Volume", "100.5"], ["Settle", "T#1s500ms"], ["Name", "'it$'s'"], ["Cap", "PUMP"],
                                ["Slot[1]", "1.0"], ["Slot[2]", "2.0"], ["Shift", "3"]])
        self.assertTrue(all(same and not problem for _, same, problem in self.ask("compare", items=rows)["rows"]))

    def test_every_value_survives_writing_and_reading(self):
        enums = {"E": {0: "OFF", 1: "ON"}}
        for ts, values in (("REAL", [0.1, 1e20, -3.4028234663852886e38, 1.1754943508222875e-38, 0.0]), ("LREAL", [0.1, 1 / 3, 1e300, -5e-324]),
                           ("TIME", [0, 1, 90_061_001, -1500]), ("BOOL", [True, False]), ("WORD", [65535]), ("LINT", [-2**63]),
                           ("STRING", ["", "it's", "a$b;", "two\nlines\ttab"]), ("ENUM:E", [1])):
            for v in values:
                with self.subTest(ts, v=v):
                    self.assertEqual(parse_value(ts, literal(ts, v, enums), enums), _conv(ts, ts, v) if ts == "REAL" else v)


class Manage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.book = RecipeBook(Path(tmp.name) / "plc-recipes")
        self.rt = Runtime()
        self.plc("download", source=PROGRAM, origins=[], cycle_ms=10, program="P")
        self.plc("control", action="stop")
        self.desk = Librarian(Path(tmp.name) / "plc-library", self.book, self.plc)

    def plc(self, op, **args):
        return self.rt.handle(dict(args, op=op, name="Filler"), "test")

    def ask(self, op, **args):
        r = self.desk.handle(dict(args, op=op))
        if not r["ok"]:
            raise CellError(r["error"])
        return r["result"]

    def save(self, source):
        return self.ask("recipe_save", cells=[dict(code=True, source=source)], active=0)

    def test_versions_compare_restore(self):
        self.assertEqual(self.save(A)["message"], "Saved Shampoo V1")
        self.assertEqual(self.save(A)["message"], "Shampoo V1 is unchanged")
        changed = A.replace("500.0", "480.0").replace("  Cap := E_Cap.Screw;\n", "  Shift := 1;\n")
        self.assertEqual(self.save(changed)["message"], "Saved Shampoo V2")
        info = self.ask("list")["recipes"][0]
        self.assertEqual((info["version"], info["description"], info["items"][0]), (2, "Thick\nproduct", dict(name="Volume", value="480.0", text="ml")))
        rows = self.ask("recipe_describe", name="Shampoo", version=2, against=1)["rows"]
        self.assertEqual([(r["name"], r["value"], r["other"], r["same"]) for r in rows],
                         [("Volume", "480.0", "500.0", False), ("Settle", "T#2s", "T#2s", True), ("Shift", "1", None, False),
                          ("Cap", None, "E_Cap.Screw", False)])
        self.assertIn("Saved Shampoo V3. It has the values of V1", self.ask("recipe_restore", name="shampoo", version=1)["message"])
        self.assertEqual(self.book.source("Shampoo", 3), self.book.source("Shampoo", 1))
        self.assertEqual(list(self.book.versions("Shampoo")), [1, 2, 3])

    def test_load_and_read(self):
        self.save(A)
        self.assertEqual(self.ask("recipe_load", name="Shampoo", version=1)["message"], "Loaded Shampoo V1 into PLC Filler: 3 values")
        self.plc("write", items=[["Volume", "512.25"]])
        info = self.ask("recipe_describe", name="Shampoo", version=1, against="plc")
        self.assertEqual((info["against"], [r["same"] for r in info["rows"]], info["rows"][0]["other"]),
                         ("PLC Filler", [False, True, True], "512.25"))
        self.ask("recipe_read", name="Shampoo", version=1, new="Shampoo")
        self.assertEqual(self.book.source("Shampoo", 2), A.replace("500.0", "512.25") + "\n")      # comments and spelling stay
        self.ask("recipe_read", name="Shampoo", version=1, new="Volume")
        self.assertIn("RECIPE Volume\n  Volume := 512.25;", self.book.source("Volume", 1))
        self.save("RECIPE Other\n  Volume := 1.0;\n  Wrong := 1;\nEND_RECIPE")
        for op in ("recipe_load", "recipe_read"):
            with self.assertRaisesRegex(CellError, "No variable 'Wrong'"):
                self.ask(op, name="Other", version=1, new="Other")
        self.assertEqual(self.plc("read", paths=["Volume"])["variables"][0]["value"], "512.25")
        self.assertIn("No variable", self.ask("recipe_describe", name="Other", version=1, against="plc")["rows"][1]["problem"])

    def test_copy_rename_delete(self):
        self.save(A)
        self.save(A.replace("500.0", "1.0"))
        self.ask("recipe_copy", name="Shampoo", version=1, new="Soap")
        self.assertEqual(self.book.source("Soap", 1), A.replace("RECIPE Shampoo", "RECIPE Soap") + "\n")
        for bad in ("Soap", "a b", "../x", "CON", "IF", ""):
            with self.subTest(bad), self.assertRaises(CellError):
                self.ask("recipe_copy", name="Shampoo", version=1, new=bad)
        self.ask("recipe_rename", name="Shampoo", new="Volume")              # the variable keeps its name
        self.assertEqual((self.book.names(), list(self.book.versions("Volume"))), (["Soap", "Volume"], [1, 2]))
        self.assertIn("RECIPE Volume\n  Volume := 1.0", self.book.source("Volume", 2))
        self.ask("recipe_delete", name="Volume")
        with self.assertRaisesRegex(CellError, "There is no 'Volume' in your recipes"):
            self.ask("recipe_load", name="Volume", version=1)

    def test_new_and_edit(self):
        cells = [dict(code=True, source="RUN;")]
        r = self.ask("recipe_new", new="First", cells=cells, active=0)
        text = r["added"][0]["source"]
        self.assertEqual((r["added"][0]["at"], r["focus"]), (1, 1))
        self.assertTrue(text.startswith("RECIPE First\n  Volume  := 100.5;\n"), text)
        self.assertEqual(self.save(text)["message"], "Saved First V1")
        self.assertEqual(self.ask("recipe_edit", name="First", version=1, cells=cells, active=0)["added"][0]["source"], text)

    def test_a_damaged_file_is_named(self):
        self.save(A)
        (self.book.folder / "Shampoo" / "V2.st").write_text("RECIPE Shampoo\nx := ;\nEND_RECIPE", encoding="utf-8")
        self.assertRegex(self.ask("list")["recipes"][0]["error"], "Recipe Shampoo V2, line 2")
        self.assertEqual(self.ask("recipe_describe", name="Shampoo", version=1)["items"][0]["value"], "500.0")


class OnTheDashboard(unittest.TestCase):
    """What the operator saves"""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.book = RecipeBook(Path(tmp.name) / "plc-recipes")
        self.recipe = split_cell("n := 1;   // not this\n\n" + A)[0][0].recipe

    def test_a_recipe_from_a_cell_keeps_its_original(self):
        self.assertEqual(self.book.edit(self.recipe, "Shampoo", {"VOLUME": "480.0"}), ("Shampoo", 2, True))
        self.assertEqual(self.book.source("Shampoo", 1), A + "\n")
        self.assertEqual(self.book.source("Shampoo", 2), A.replace("500.0", "480.0") + "\n")
        self.assertEqual(self.book.edit(self.book.load("Shampoo")[0], "Shampoo", {}), ("Shampoo", 2, False))

    def test_a_new_recipe(self):
        self.assertEqual(self.book.edit(self.recipe, "Mint", {"SETTLE": "T#3s"}), ("Mint", 1, True))
        text = self.book.source("Mint", 1)
        self.assertTrue(text.startswith("RECIPE Mint\n  Volume := 500.0;   // ml\n  Settle := T#3s;"), text)
        self.assertEqual(self.book.names(), ["Mint"])

    def test_nothing_else_gets_in(self):
        for new, value in (("a b", "1.0"), ("IF", "1.0"), ("", "1.0"), ("../x", "1.0"), ("Shampoo", ""), ("Shampoo", "1.0; Extra := 2"),
                           ("Shampoo", "1 + 1"), ("Shampoo", "'open"), ("Shampoo", "1; END_RECIPE RUN")):
            with self.subTest(new, value=value), self.assertRaises(CellError):
                self.book.edit(self.recipe, new, {"VOLUME": value})
        self.assertEqual([len(self.book.versions(n)) for n in self.book.names()], [])


class Example(unittest.TestCase):
    def test_every_batch_follows_its_recipe(self):
        folder = helpers.ROOT / "notebooks"
        cells = ["".join(c["source"]) for c in json.loads((folder / "10_shampoo_plant.ipynb").read_text(encoding="utf-8"))["cells"] if c["cell_type"] == "code"]
        project = Project("T")
        for i, c in enumerate(cells):
            project.update(split_cell(c)[0], str(i), "")
        self.assertEqual(len(project.recipes), 3)
        for recipe in project.recipes.values():
            plc = VirtualPLC(project.build()[0], verbose=False)
            for path, text in recipe.writes():
                plc.set(path, parse_value(plc._resolve(path)[3], text, plc.enums))
            plc.scan()
            self.assertTrue(plc.get("t_bRecipeOk"), plc.get("s_sMessage"))
            plc.set("i_bStart", True)
            got, before, hottest, perfume_at = {}, 0.0, 0.0, 0.0
            for n in range(6000):
                plc.scan()
                plc.set("i_bStart", False)
                level = plc.get("s_fLevel")
                for valve in ("Water", "Surfactant", "Care", "Perfume"):
                    if plc.get(f"q_b{valve}Valve"):
                        got[valve] = got.get(valve, 0.0) + level - before
                        if valve == "Perfume":
                            perfume_at = max(perfume_at, plc.get("s_fTemperature"))
                before, hottest = level, max(hottest, plc.get("s_fTemperature"))
                if plc.get("s_nBatches"):
                    break
            self.assertEqual((plc.state, plc.get("s_nBatches"), level, plc.get("s_bCanLoad")), ("RUN", 1, 0.0, True))
            for valve, kg in got.items():
                self.assertAlmostEqual(kg, plc.get(f"s_f{valve}Kg"), 2)
            self.assertEqual(len(got), 4)
            self.assertAlmostEqual(hottest, plc.get("s_fMixTemp"), delta=0.2)
            self.assertLessEqual(perfume_at, 35.0)
        plc.set("s_fWaterKg", 990.0)
        plc.set("i_bStart", True)
        plc.scan()
        self.assertEqual((plc.get("s_bRunning"), plc.get("s_sMessage")), (False, "More than 1000 kg"))
        # Stop keeps the batch, Discard empties the vessel without counting
        plc.set("s_fWaterKg", 300.0)
        plc.scan()
        plc.set("i_bStart", False)
        for _ in range(100):
            plc.scan()
        plc.set("i_bStop", True)
        plc.scan()
        plc.set("i_bStop", False)
        level = plc.get("s_fLevel")
        for _ in range(100):
            plc.scan()
        self.assertEqual((plc.get("s_fLevel"), plc.get("q_bWaterValve"), plc.get("s_bCanLoad")), (level, False, False))
        plc.set("i_bDiscard", True)
        for _ in range(500):
            plc.scan()
        self.assertEqual((plc.get("s_fLevel"), plc.get("s_nBatches"), plc.get("s_bCanLoad")), (0.0, 1, True))
        book = RecipeBook(folder / "plc-recipes")                            # the first saved ones are those of the cell
        self.assertEqual(book.load("Shampoo_Classic", 2)[0].writes(), project.recipes["SHAMPOO_CLASSIC"].writes())


if __name__ == "__main__":
    unittest.main()

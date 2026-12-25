import asyncio
import json
import tempfile
import unittest

import helpers
from plc_notebook.client import Client, stop_runtime
from plc_notebook.dashboard import Dashboard
from plc_notebook.engine import VirtualPLC
from plc_notebook.project import CellError, split_cell
from plc_notebook.recipe_book import RecipeBook
from plc_notebook.runtime import RuntimeFault

SOURCE = """PROGRAM PLC_PRG
VAR
    Start AT %IX0.0 : BOOL;
    On : BOOL;
    Speed : LREAL := 5.0;
    count : INT;
    Marks : ARRAY[2..3] OF LREAL;
    Long : ARRAY[1..3] OF LREAL;
    edge : R_TRIG;
    X1, X2 : AXIS_REF;
    p1, p2 : MC_Power;
END_VAR
edge(CLK := Start);
IF edge.Q THEN count := count + 1; END_IF
p1(Axis := X1, Enable := On);
p2(Axis := X2, Enable := On);
END_PROGRAM
"""


def layout(body, head="DASHBOARD 'T'"):
    return split_cell(f"{head}\n{body}\nEND_DASHBOARD")[1][0].args[0]


class Language(unittest.TestCase):
    def test_groups_options_and_neighbouring_commands(self):
        chunks, commands = split_cell("RUN;\nDASHBOARD 'T' ON Line1\nLAMP : a.b[2];\nGROUP 'G'\n// comment\n"
                                      "SLIDER 'S' : v (MIN := -5, MAX := 1.5, UNIT := '%', ENABLE := ok);\nEND_GROUP\n"
                                      "END_DASHBOARD\nSTOP;")
        self.assertEqual(([], ["RUN", "DASHBOARD", "STOP"]), (chunks, [c.name for c in commands]))
        found = commands[1].args[0]
        self.assertEqual((found.title, found.plc, [g["title"] for g in found.groups]), ("T", "Line1", ["", "G"]))
        self.assertEqual((found.elements[0]["names"], found.elements[0]["text"]), (["a.b[2]"], "a.b[2]"))
        self.assertEqual(found.elements[1]["options"], {"min": -5, "max": 1.5, "unit": "%", "enable": "ok"})

    def test_mistakes_are_explained_with_their_line(self):
        for body, text in (("LAMPE : a;", "Unexpected 'LAMPE'"),
                           ("LAMP 'x';", "Expected ':'"),
                           ("LAMP : a", "Expected ';'"),
                           ("LAMP : a (UNIT := 'mm');", "has no option UNIT"),
                           ("LAMP : a (COLOR := PINK);", "one of GREEN"),
                           ("LAMP : a, b;", "one variable"),
                           ("AXES : X;", "needs MIN"),
                           ("SLIDER : a (MIN := 5, MAX := 5);", "MIN must be smaller"),
                           ("GROUP 'a'\nLAMP : a;", "no END_GROUP"),
                           ("MOTOR : a (MAX := 0);", "MAX must be greater"),
                           ("CONVEYOR : a (COUNT := n);", "COUNT needs MAX"),
                           ("CONVEYOR : a (SPEED := n);", "has no option SPEED"),
                           ("AXES : a, b (MIN := 0, MAX := 9, TARGET := n);", "only one axis"),
                           ("PICKPLACE : a, b (MIN := 0, MAX := 9);", "needs DEPTH"),
                           ("PICKPLACE : a (MIN := 0, MAX := 9, DEPTH := 9, SIZE := 1, PICK := n, BOXX := n, BOXZ := n, GRIPPER := On, HELD := On, COUNT := count);", "needs two axes"),
                           ("", "is empty")):
            with self.subTest(body), self.assertRaises(CellError) as e:
                layout(body)
            self.assertIn(text, str(e.exception))
            self.assertRegex(str(e.exception), r"^line \d")
        with self.assertRaisesRegex(CellError, "line 1: DASHBOARD has no END_DASHBOARD"):
            split_cell("DASHBOARD 'T'\nLAMP : a;")


class Operation(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        stop_runtime()

    def setUp(self):
        self.plc = self._testMethodName
        self.client = Client("dashboard test")
        self.addCleanup(self.client.close)
        self.client.call("download", name=self.plc, source=SOURCE, origins=[], cycle_ms=10, program="PLC_PRG")

    def value(self, name):
        return self.client.call("values", name=self.plc, paths=[name])["rows"][0][1]

    def operate(self, body, messages, seconds=0.3, leave=False):
        """Open a dashboard, send what its view would send, and return (dashboard, messages to the view)."""
        sent = []

        async def main():
            board = Dashboard(self.client, self.plc, layout(body))
            board.send = sent.append
            board.start()
            for m in messages:
                board._on_message(None, m, [])
            await asyncio.sleep(seconds)
            if leave:
                self.assertTrue(self.value("Start"))
            board.close()
            return board
        return asyncio.run(main()), sent

    def test_values_and_axis_states_arrive(self):
        board, sent = self.operate("SWITCH : On;\nSTATES : X1;\nAXES : X1, X2 (MIN := 0, MAX := 9);\nVALUE : speed;",
                                   [dict(type="write", element=0, value=True, id=1, view="v")])
        self.assertIn(dict(type="written", element=0, id=1, view="v"), sent)
        data = [m for m in sent if m["type"] == "data"][-1]
        json.dumps(data, allow_nan=False)
        state = board.elements[1]["refs"][0][0]
        self.assertEqual(data["values"][state], [1, "STANDSTILL (1)"])
        self.assertEqual(data["values"][board.elements[3]["refs"][0]], [5.0, "5"])
        self.assertGreater(len([m for m in sent if m["type"] == "data"]), 2)

    def test_every_short_click_reaches_the_program(self):
        clicks = [dict(type="write", element=0, value=v) for v in (True, False)]
        self.operate("BUTTON : Start;", clicks)
        self.assertEqual((self.value("count"), self.value("Start")), (1, False))

    def test_clicks_are_not_lost_when_the_plc_is_late(self):
        """Each cycle should take 10 ms, but the program needs much longer than a short click."""
        slow = SOURCE.replace("edge(CLK", "FOR k := 1 TO 400000 DO ; END_FOR\nedge(CLK").replace(
            "    count : INT;", "    count : INT;\n    k : DINT;")
        self.client.call("download", name=self.plc, source=slow, origins=[], cycle_ms=10, program="PLC_PRG")
        clicks = [dict(type="write", element=0, value=v) for v in (True, False)] * 3
        self.operate("BUTTON : Start;", clicks, seconds=7)
        info = self.client.call("values", name=self.plc, paths=[])["info"]
        self.client.call("control", name=self.plc, action="stop")
        self.assertGreater(info["max_us"], 50_000)
        self.assertEqual((self.value("count"), self.value("Start")), (3, False))

    def test_closing_releases_a_pressed_button(self):
        self.operate("BUTTON : Start;", [dict(type="write", element=0, value=True)], leave=True)
        self.assertFalse(self.value("Start"))

    def test_input_is_checked_and_displays_cannot_write(self):
        _, sent = self.operate("INPUT : Speed;\nVALUE : count;",
                               [dict(type="write", element=0, value="7.5", id=1), dict(type="write", element=0, value="abc", id=2),
                                dict(type="write", element=1, value="99", id=3)], seconds=0.8)
        self.assertEqual((self.value("Speed"), self.value("count")), (7.5, 0))
        self.assertTrue(any(m["type"] == "error" and "abc" in m["text"] for m in sent))

    def test_machines_get_their_signals(self):
        async def build():
            return Dashboard(self.client, self.plc, layout(
                "MOTOR 'M' : On (SPEED := Speed);\nMOTOR : Speed;\nCONVEYOR : On (POSITION := Speed, COUNT := count, MAX := 3);"))
        board = asyncio.run(build())
        self.assertEqual([p.upper() for p in board.paths], ["SPEED", "ON", "COUNT"])
        self.assertEqual(board.elements[0]["options"], {"speed": 0})
        self.assertEqual(board.elements[2]["options"], {"position": 0, "count": 2, "max": 3})

    def recipes(self, body, messages):
        """Open a dashboard with recipes, send what its view would send -> (dashboard, answers)"""
        known = {c.recipe.name: c.recipe for c in split_cell(
            "RECIPE Fast Speed := 9.5; count := 4; END_RECIPE RECIPE Slow Speed := 2.0; count := 1; END_RECIPE RECIPE Bad On := 5; END_RECIPE")[0]}
        sent = []

        async def main():
            b = Dashboard(self.client, self.plc, layout(body), lambda name, version: (known[name], f"V{version}" if version else "from this notebook"), self.book)
            b.send = sent.append
            b.start()
            await asyncio.sleep(0.2)
            for m in messages:
                b._on_message(None, dict(m, element=0, view="v"), [])
            edits = sum(m["type"] == "edit" for m in messages)
            for _ in range(100):                                     # a busy computer needs longer
                await asyncio.sleep(0.05)
                if sum(m["type"] == "edited" for m in sent) >= edits:
                    break
            await asyncio.sleep(0.5)
            b.close()
            return b
        with tempfile.TemporaryDirectory() as tmp:
            self.book = RecipeBook(tmp)
            self.book.save("RECIPE Other\nSpeed := 1.0;\nEND_RECIPE")            # has other variables, so it is not shown
            b = asyncio.run(main())
            self.saved = {n: [self.book.source(n, v) for v in self.book.versions(n)] for n in self.book.names()}
        return b, sent

    def test_recipe_is_loaded_and_compared(self):
        self.client.call("write", name=self.plc, items=[["On", "TRUE"]])
        b, sent = self.recipes("RECIPES 'R' : Fast, Slow V3 (ENABLE := On);", [dict(type="write", value="Fast", id=1)])
        self.assertEqual([(r["name"], r["origin"]) for r in b.elements[0]["recipes"]], [("Fast", "from this notebook"), ("Slow V3", "V3")])
        states = [[[row[1] for row in s] for s in m["states"]] for m in sent if m["type"] == "recipes"]
        self.assertEqual((states[0][0][0], states[-1]), (False, [[True, True], [False, False]]))
        self.assertEqual((self.value("Speed"), self.value("count")), (9.5, 4))
        self.assertTrue(any(m["type"] == "written" and m["id"] == 1 for m in sent))
        self.client.call("write", name=self.plc, items=[["On", "FALSE"]])
        _, sent = self.recipes("RECIPES 'R' : Fast, Slow (ENABLE := On);", [dict(type="write", value="Slow", id=1)])
        self.assertTrue(any("not possible while On is FALSE" in m.get("text", "") for m in sent))
        self.assertEqual(self.value("Speed"), 9.5)
        with self.assertRaisesRegex(RuntimeFault, "line 2: recipe Bad does not fit PLC"):
            self.recipes("RECIPES : Fast, Bad;", [])

    def test_operator_makes_and_changes_recipes(self):
        def edit(name, base="Fast", new=False, **values):
            return dict(type="edit", base=base, new=new, name=name, values=values)
        speed = self.value("Speed")
        edits = [edit("Fast", Speed="8.5"), edit("Mint", new=True, Speed="7.25"), edit("Slow", new=True), edit("Fast", Speed="quick", count="99999"),
                 edit("a b", new=True), edit("Fast", count="5; Speed := 1"), edit("Mint", base="Mint", count="6")]
        self.client.call("write", name=self.plc, items=[["On", "TRUE"]])
        _, sent = self.recipes("RECIPES : Fast, Slow (EDIT := On);", edits)
        answers = [m for m in sent if m["type"] == "edited"]
        self.assertEqual([m["ok"] for m in answers], [True, True, False, False, False, False, True], answers)
        self.assertEqual(answers[0]["text"], "Saved Fast V2. Press Load to use it")
        self.assertIn("already is a recipe Slow", answers[2]["text"])
        self.assertRegex(answers[3]["text"], "quick.*\n.*99999")
        self.assertEqual({n: len(v) for n, v in self.saved.items()}, {"Fast": 2, "Mint": 2, "Other": 1})
        last = [m for m in sent if m["type"] == "recipes"][-1]["recipes"]
        self.assertEqual([(r["name"], r["origin"], [i[1] for i in r["items"]]) for r in last],
                         [("Fast", "V2", ["8.5", "4"]), ("Slow", "from this notebook", ["2.0", "1"]), ("Mint", "V2", ["7.25", "6"])])
        self.assertEqual(self.value("Speed"), speed)                         # saving does not load
        self.client.call("write", name=self.plc, items=[["On", "FALSE"]])
        _, sent = self.recipes("RECIPES : Fast, Slow (EDIT := On);", edits[:1])
        self.assertEqual([m["ok"] for m in sent if m["type"] == "edited"], [False])
        self.assertEqual(list(self.saved), ["Other"])
        _, sent = self.recipes("RECIPES : Fast, Slow;", edits[:1])
        self.assertFalse([m for m in sent if m["type"] == "edited"])

    def test_mixer_gets_its_signals(self):
        async def build():
            return Dashboard(self.client, self.plc, layout("MIXER : On (LABELS := 'Water', LEVEL := Speed, MAX := 5, DRAIN := On);"))
        board = asyncio.run(build())
        self.assertEqual(board.elements[0]["options"], {"labels": ["Water"], "level": 1, "max": 5, "drain": 0} if board.paths[0] == "On" else
                         {"labels": ["Water"], "level": 0, "max": 5, "drain": 1})
        for body, text in (("MIXER : On (MAX := 5);", "needs LEVEL"), ("MIXER : On (LEVEL := Speed, MAX := 5, LABELS := 'a, b');", "one text for each valve"),
                           ("RECIPES : A V2 (EDIT := On);", "Leave out the version"), ("ENERGY : a, b, c (LEVEL := d);", "needs four powers"),
                           ("ENERGY : a, b, c, d;", "needs LEVEL"), ("ENERGY : a, b, c, d (LEVEL := e, MAX := 0);", "MAX must be greater")):
            with self.subTest(body), self.assertRaisesRegex(CellError, text):
                layout(body)

    def test_energy_gets_its_signals(self):
        async def build(line):
            return Dashboard(self.client, self.plc, layout(line))
        e = asyncio.run(build("ENERGY : Speed, Speed, Speed, Speed (LEVEL := Speed);")).elements[0]
        self.assertEqual((e["text"], e["refs"], e["options"]), ("", [0, 0, 0, 0], {"level": 0}))
        with self.assertRaisesRegex(RuntimeFault, "On must be a number"):
            asyncio.run(build("ENERGY : Speed, Speed, Speed, On (LEVEL := Speed);"))

        e = asyncio.run(build("ENERGY : Speed, Speed, Speed, Speed (LEVEL := Speed, LABELS := 'Generator, Grid, Battery, Computers', FAILED := On);")).elements[0]
        self.assertEqual((e["options"]["labels"][3], e["options"]["failed"] != e["options"]["level"]), ("Computers", True))
        with self.assertRaisesRegex(CellError, "needs four texts"):
            layout("ENERGY : a, b, c, d (LEVEL := e, LABELS := 'x, y');")

    def test_cooling_gets_its_signals(self):
        async def build(line):
            return Dashboard(self.client, self.plc, layout(line))
        body = "COOLING : Speed, Speed (CHIP := Speed, COLD := Speed, WARM := Speed, FLOW := Speed, MAX := 9, FAULT2 := On);"
        e = asyncio.run(build(body)).elements[0]
        self.assertEqual((e["refs"][0], e["options"]["chip"], e["options"]["max"]), (e["refs"][1], e["refs"][0], 9))
        self.assertNotEqual(e["options"]["fault2"], e["refs"][0])
        for wrong, text in ((body.replace("Speed, Speed (", "Speed ("), "needs the speeds of two pumps"), (body.replace("CHIP := Speed, ", ""), "needs CHIP"),
                            (body.replace("MAX := 9", "MAX := 0"), "MAX must be greater")):
            with self.subTest(wrong), self.assertRaisesRegex(CellError, text):
                layout(wrong)

    def test_axis_marks_get_their_signals(self):
        async def build():
            return Dashboard(self.client, self.plc, layout(
                "AXES : X1 (MIN := 0, MAX := 9, TARGET := Speed, HOME := Marks[2], POINTS := Marks);"))
        board = asyncio.run(build())
        o = board.elements[0]["options"]
        self.assertEqual([board.paths[o["target"]], board.paths[o["home"]]], ["Speed", "Marks[2]"])
        self.assertEqual([(i, board.paths[r]) for i, r in o["points"]], [(2, "Marks[2]"), (3, "Marks[3]")])

    def test_conveyor_example_fills_its_box(self):
        cells = json.loads((helpers.ROOT / "notebooks" / "01_conveyor.ipynb").read_text(encoding="utf-8"))["cells"]
        plc = VirtualPLC(next(s for s in ("".join(c["source"]) for c in cells) if s.startswith("PROGRAM")), verbose=False)

        def run(seconds):
            for _ in range(seconds * 100):
                plc.scan()
            return [plc[f"PLC_PRG.{n}"] for n in ("q_bMotor", "s_fbCounter.CV", "q_bFull")]
        for _ in range(2):                           # the second box works like the first one
            plc.set("i_bStartBtn", True)
            plc.scan()
            plc.set("i_bStartBtn", False)
            self.assertEqual(run(2), [True, 0, False])
            self.assertEqual(run(8), [False, 3, True])
            plc.set("i_bStopBtn", True)
            plc.scan()
            plc.set("i_bStopBtn", False)
            self.assertEqual(run(1), [False, 0, False])

    def test_wrong_variables_are_reported_before_display(self):
        for body, text in (("LAMP : Speed;", "line 2: Speed must be of type BOOL, but it is LREAL"),
                           ("LAMP : Nope;", "line 2: No variable 'Nope'"),
                           ("STATES : p1;", "of type AXIS_REF, but it is MC_POWER"),
                           ("TREND : On;", "a number"),
                           ("VALUE : X1;", "a single value"),
                           ("BUTTON : On (ENABLE := count);", "count must be of type BOOL"),
                           ("MOTOR : X1;", "a BOOL or a number"),
                           ("MOTOR : On (SPEED := On);", "On must be a number"),
                           ("CONVEYOR : Speed;", "of type BOOL"),
                           ("AXES : X1 (MIN := 0, MAX := 9, POINTS := Speed);", "must be an ARRAY of numbers"),
                           ("AXES : X1 (MIN := 0, MAX := 9, POINTS := Marks[2]);", "must be an ARRAY of numbers"),
                           ("AXES : X1 (MIN := 0, MAX := 9, HOME := On);", "On must be a number"),
                           ("PICKPLACE : X1, X2 (MIN := 0, MAX := 9, DEPTH := 9, SIZE := 1, PICK := Speed, BOXX := Marks, BOXZ := Speed, GRIPPER := On, HELD := On, COUNT := count);", "must be an ARRAY of numbers"),
                           ("PICKPLACE : X1, X2 (MIN := 0, MAX := 9, DEPTH := 9, SIZE := 1, PICK := Speed, BOXX := Marks, BOXZ := Long, GRIPPER := On, HELD := On, COUNT := count);", "same number of places")):
            with self.subTest(body), self.assertRaises(RuntimeFault) as e:
                async def build():
                    Dashboard(self.client, self.plc, layout(body))
                asyncio.run(build())
            self.assertIn(text, str(e.exception))


if __name__ == "__main__":
    unittest.main()

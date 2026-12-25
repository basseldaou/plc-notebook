"""Language elements of IEC 61131-3 that the examples do not use."""
import tempfile
import unittest

import helpers
from plc_notebook.blocks import UserLibrary
from plc_notebook.config import parse_config
from plc_notebook.engine import VirtualPLC


def run(source, cycles=1, **kw):
    plc = VirtualPLC(source, verbose=False, **kw)
    for _ in range(cycles):
        plc.scan()
    return plc


assert helpers.SRC


class Language(unittest.TestCase):
    def values(self, declarations, code, before="", cycles=1):
        plc = run(f"{before}\nPROGRAM P\nVAR\n{declarations}\nEND_VAR\n{code}\nEND_PROGRAM", cycles)
        self.assertEqual(plc.state, "RUN", plc.fault)
        return plc

    def test_structures_are_copied_and_start_with_their_values(self):
        types = "TYPE ST_A : STRUCT nA : INT := 3; aB : ARRAY[1..2] OF REAL; END_STRUCT END_TYPE"
        p = self.values("stX, stY : ST_A; aZ : ARRAY[1..2] OF ST_A; nR : INT;", "stX.aB[2] := 1.5; stY := stX; stX.nA := 9; aZ[2] := stY; aZ[2].nA := 7; nR := stY.nA;", types)
        self.assertEqual((p.get("stY.nA"), p.get("stY.aB[2]"), p.get("stX.nA"), p.get("aZ[2].nA"), p.get("nR")), (3, 1.5, 9, 7, 3))

    def test_tables(self):
        p = self.values("aTab : ARRAY[1..2, 1..3] OF INT; nS, i, j : INT;", "nS := 0; FOR i := 1 TO 2 DO FOR j := 1 TO 3 DO aTab[i, j] := i * 10 + j; nS := nS + aTab[i, j]; END_FOR END_FOR")
        self.assertEqual((p.get("nS"), p.get("aTab[2,3]")), (11 + 12 + 13 + 21 + 22 + 23, 23))

    def test_type_names(self):
        p = self.values("nA : T_Small := 4;", "nA := nA + 1;", "TYPE T_Small : INT (0..5); END_TYPE")
        self.assertEqual(p.get("nA"), 5)

    def test_dates(self):
        p = self.values("dA : DATE; dtB : DT; tdC : TOD; tD : TIME;", "dA := D#2026-12-24; tdC := TOD#06:30:00; dtB := CONCAT_DATE_TOD(dA, tdC); tD := dtB - DT#2026-12-24-06:00:00;")
        self.assertEqual(p.fmt("tD"), "T#30m")

    def test_several_tasks(self):
        text = ("CONFIGURATION C RESOURCE R ON VirtualPLC TASK Fast (INTERVAL := T#10ms, PRIORITY := 1); TASK Slow (INTERVAL := T#100ms, PRIORITY := 5);"
                " PROGRAM Main WITH Fast : P; PROGRAM Other WITH Slow : Q; END_RESOURCE END_CONFIGURATION")
        cfg = parse_config(text)
        plc = run("PROGRAM P VAR n : DINT; END_VAR n := n + 1; END_PROGRAM PROGRAM Q VAR n : DINT; END_VAR n := n + 1; END_PROGRAM", 100,
                  cycle_ms=cfg.cycle_ms, main=cfg.program, tasks=cfg.tasks)
        names = {r["name"]: r["value"] for r in plc.variables()}
        self.assertEqual((names.get("n"), names.get("Other.n")), ("100", "10"), names)

    def test_library_takes_structures(self):
        with tempfile.TemporaryDirectory() as folder:
            lib = UserLibrary(folder)
            lib.save("TYPE ST_A : STRUCT nA : INT; aB : ARRAY[1..2] OF REAL; END_STRUCT END_TYPE", {})
            lib.save("TYPE T_B : INT (0..5); END_TYPE", {})
            self.assertEqual(lib.describe("ST_A", 1)["members"], ["nA : INT", "aB : ARRAY[1..2] OF REAL"])
            self.assertEqual(lib.describe("T_B", 1)["members"], ["INT"])


if __name__ == "__main__":
    unittest.main()

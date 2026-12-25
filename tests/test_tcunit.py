"""Runs the TcUnit tests in tests/tcunit against the example notebooks, on the virtual PLC.

TcUnit itself needs TwinCAT. Here a small stand-in plays its part, so that the same test files work in both. It takes the
declarations of all functions and asserts from the TcUnit sources: a call that TcUnit does not know does not build here either.
Set PLC_NOTEBOOK_TCUNIT to a clone of https://github.com/tcunit/TcUnit. Without it, these tests are skipped.

    python test_tcunit.py            all examples, with one line for each test
    python test_tcunit.py 01 13      only these
"""
import json
import os
import re
import sys
import unittest
from pathlib import Path

import helpers
from plc_notebook.engine import VirtualPLC

TESTS = Path(__file__).parent / "tcunit"
TCUNIT = Path(os.environ.get("PLC_NOTEBOOK_TCUNIT") or helpers.ROOT.parent / "PlcTestDrivenDevelopment") / "TcUnit" / "TcUnit" / "POUs"
MAX_SECONDS = 600                     # PLC time. TcUnit has no limit of its own: a test that never ends would run for ever
WRITE = r"WRITE_PROTECTED_(\w+)\(Ptr := ADR\(([^()]+)\), Value := (.+)\);"
UNIT = r"^(?:(PROGRAM|FUNCTION_BLOCK|FUNCTION|INTERFACE|TYPE)\b.*?\bEND_\1|VAR_GLOBAL\b.*?\bEND_VAR)\b"


def declarations():
    """{name: declaration} of the free functions and of the asserts with single values"""
    out = {}
    for p in (TCUNIT / "Functions").glob("*TEST*.TcPOU"):
        out[p.stem] = re.search(r"<Declaration><!\[CDATA\[(.*?)\]\]>", p.read_text(encoding="utf-8-sig"), re.S)[1]
    suite = (TCUNIT / "FB_TestSuite.TcPOU").read_text(encoding="utf-8-sig")
    for name, text in re.findall(r'<Method Name="(Assert\w+)".*?<Declaration><!\[CDATA\[(.*?)\]\]>', suite, re.S):
        out[name] = text
    return out


def stub(name, declaration):
    """An empty function with the inputs of the original. The stand-in replaces its code after the build."""
    inputs = re.search(r"VAR_INPUT(.*?)END_VAR", declaration, re.S)
    pins = "".join(f" {n} : {t};" for n, t in re.findall(r"^\s*(\w+)\s*:\s*([\w()]+)\s*;", inputs[1] if inputs else "", re.M))
    pins = pins.replace("T_MaxString", "STRING[255]")
    return f"FUNCTION {name} : BOOL" + (f" VAR_INPUT{pins} END_VAR" if pins else "") + " END_FUNCTION\n"


def example(name):
    """(declarations of the notebook, cycle time in ms)"""
    cells = ["".join(c["source"]) for c in json.loads((helpers.ROOT / "notebooks" / f"{name}.ipynb").read_text(encoding="utf-8"))["cells"]
             if c["cell_type"] == "code"]
    text = "\n".join(c for c in cells if not re.search(r"\bF\w*_New", c))
    interval = re.search(r"INTERVAL := T#(\d+)ms", text)
    cycle = int(interval[1]) if interval else 10
    uses = [(helpers.ROOT / "notebooks" / "plc-library" / n / f"V{v}.st").read_text(encoding="utf-8") for n, v in re.findall(r"^USES (\w+) V(\d+);", text, re.M)]
    text = re.sub(r"^CONFIGURATION\b.*?^END_CONFIGURATION", "", text, flags=re.S | re.M)
    return "\n".join(uses + [m[0] for m in re.finditer(UNIT, text, re.S | re.M)]), cycle


class StandIn:
    """What TcUnit does between RUN and the result list"""

    def __init__(self, path):
        self.text = text = path.read_text(encoding="utf-8")
        known = declarations()
        self.suites = re.findall(r"^\s*(\w+)\s*:\s*(\w+_Test);", text[text.index("PROGRAM PRG_TEST"):], re.M)
        self.tests = {s: {} for s, _ in self.suites}         # suite -> name -> dict
        self.turn = dict.fromkeys(self.tests, 1)             # suite -> number of the ordered test that may run
        code = text.replace(" EXTENDS TcUnit.FB_TestSuite", "")
        code = code.replace("TcUnit.RUN();", " ".join(f"IF TCUNIT_SUITE('{s}') THEN {s}(); END_IF;" for s, _ in self.suites))
        writes = re.findall(WRITE, code)
        code = re.sub(WRITE, r"\2 := \3;", code)             # the build knows no pointers
        used = sorted(set(re.findall(r"\b(TEST\w*|IS_TEST_FINISHED|Assert\w+)\(", code)))
        for name in used:
            if name not in known:
                raise AssertionError(f"TcUnit has no {name}")
        stubs = "".join(stub(n, known[n]) for n in used) + "FUNCTION TCUNIT_SUITE : BOOL VAR_INPUT N : STRING; END_VAR END_FUNCTION\n"
        source, self.cycle = example(path.stem)
        self.plc = VirtualPLC(f"{code}\n{stubs}\n{source}", cycle_ms=self.cycle, verbose=False, main="PRG_TEST")
        for kind, target, _ in writes:                       # with a pointer, a wrong type would write into other variables
            real = self.plc._resolve(re.sub(r"\[\w+\]", "[1]", target))[3].split(":")[-1]
            if real != kind and real not in self.plc.enums:
                raise AssertionError(f"{target} is {real}, but WRITE_PROTECTED_{kind} is used")
        ns = self.plc.ns
        ns["f_TCUNIT_SUITE"] = self.begin
        for name in used:
            ns[f"f_{name.upper()}"] = getattr(self, name.lower(), None) or self.compare(name)

    def begin(self, v_n=""):
        self.suite, self.names = v_n, set()
        tests = self.tests[v_n]
        return not tests or not all(t["finished"] or t["skipped"] for t in tests.values())

    def add(self, name, ordered):
        name, tests = name.strip(), self.tests[self.suite]
        if name in self.names:
            raise AssertionError(f"Two tests are called {name}")
        self.names.add(name)
        if name not in tests:
            number = sum(t["order"] > 0 for t in tests.values()) + 1 if ordered else 0
            tests[name] = dict(order=number, finished=False, skipped=name.upper().startswith("DISABLED_"), failed=None, asserts=0, start=None)
        self.current = tests[name]
        self.ignore = self.current["skipped"] or self.current["finished"]
        return self.current

    def test(self, v_testname=""):
        self.add(v_testname, False)
        self.current["start"] = self.current["start"] or self.plc.rt.now

    def test_ordered(self, v_testname=""):
        t = self.add(v_testname, True)
        if t["skipped"]:
            return False
        if t["order"] != self.turn[self.suite]:
            self.ignore = True
            return False
        if t["finished"]:
            self.turn[self.suite] += 1                       # the next one may run
            return False
        if t["start"] is None:
            t["start"] = self.plc.rt.now
        return True

    def test_finished(self):
        if not self.ignore:
            self.current.update(finished=True, end=self.plc.rt.now)
            self.ignore = True
        return True

    def is_test_finished(self, v_testname=""):
        return self.tests[self.suite].get(v_testname.strip(), {}).get("finished", False)

    def compare(self, name):
        def check(v_expected=True, v_actual=None, v_delta=0.0, v_message="", v_condition=None):
            if self.ignore:
                return False
            if v_condition is not None:
                v_expected, v_actual = name == "AssertTrue", v_condition
            self.current["asserts"] += 1
            same = abs(v_expected - v_actual) <= v_delta if isinstance(v_expected, float) else v_expected == v_actual
            if not same and self.current["failed"] is None:     # TcUnit reports the first failure
                self.current["failed"] = f"EXP: {v_expected}, ACT: {v_actual}, MSG: {v_message}"
            return False
        return check

    def run(self):
        """-> [(suite, test, failure or None, asserts, seconds)]"""
        for _ in range(MAX_SECONDS * 1000 // self.cycle):
            self.plc.scan()
            if self.plc.state != "RUN":
                raise AssertionError(self.plc.fault)
            if all(t and all(x["finished"] or x["skipped"] for x in t.values()) for t in self.tests.values()):
                break
        out = []
        for suite, tests in self.tests.items():
            for name, t in tests.items():
                failed = t["failed"] or (None if t["finished"] or t["skipped"] else "The test did not end")
                if t["finished"] and not t["asserts"]:
                    failed = "The test checks nothing"
                out.append((suite, name, failed, t["asserts"], (t.get("end", self.plc.rt.now) - (t["start"] or 0)) / 1000))
        return out


@unittest.skipUnless(TCUNIT.exists(), "PLC_NOTEBOOK_TCUNIT does not name a clone of TcUnit")
class Examples(unittest.TestCase):
    def test_every_example_has_tests(self):
        books = {p.stem for p in (helpers.ROOT / "notebooks").glob("[0-9]*.ipynb")}
        self.assertEqual(books - {p.stem for p in TESTS.glob("*.st")}, {"02_operator"})      # has no program: it operates 01

    def check(self, path):
        for suite, name, failed, _, _ in StandIn(path).run():
            with self.subTest(f"{suite}.{name}"):
                self.assertIsNone(failed)


for _path in sorted(TESTS.glob("*.st")):              # one test for each example, so that they can run side by side
    setattr(Examples, f"test_{_path.stem}", lambda self, path=_path: self.check(path))


if __name__ == "__main__":
    chosen, total, bad = sys.argv[1:], 0, 0
    for file in sorted(TESTS.glob("*.st")):
        if chosen and not file.name.startswith(tuple(chosen)):
            continue
        print(file.stem)
        for suite_, test_, failed_, count, seconds in StandIn(file).run():
            total, bad = total + 1, bad + bool(failed_)
            print(f"  {'FAIL' if failed_ else 'ok  '} {suite_}.{test_}  ({count} asserts, {seconds:.2f} s)" + (f"\n         {failed_}" if failed_ else ""))
    print(f"\n{total} tests, {bad} failed")
    sys.exit(bool(bad))

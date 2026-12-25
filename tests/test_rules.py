"""The rules of the wiki page Names and signals hold in everything a user can copy: examples, wiki, guide, library, templates.

A name begins with the kind of the variable (i_ input, q_ output, iq_ in and out, s_ static, t_ temporary, g_ global) and its
type, and it is declared in the section of that kind. Inputs are read once into t_ or s_ variables, every output is written once
at the end and never read, every temporary variable gets its value before it is used."""
import json
import re
import unittest

import helpers
from plc_notebook.catalog import BLOCKS, _program
from plc_notebook.engine import parse_st
from plc_notebook.engine.parser import lex

PREFIX = dict(BOOL="b", REAL="f", LREAL="f", STRING="s", WSTRING="s", TIME="t", DATE="d", TOD="td", TIME_OF_DAY="td", DT="dt", DATE_AND_TIME="dt",
              **dict.fromkeys("SINT INT DINT LINT USINT UINT UDINT ULINT BYTE WORD DWORD LWORD".split(), "n"))
ENUMS = {"MC_BUFFER_MODE", "MC_DIRECTION", "MC_START_MODE", "MC_SOURCE"}
KIND = {"FUNCTION_BLOCK": "FB_", "FUNCTION": "F_", "INTERFACE": "I_"}
UNIT = r"^[ \t]*(FUNCTION_BLOCK|FUNCTION|PROGRAM|INTERFACE|TYPE)\b.*?^[ \t]*END_\1\b"


def wanted(ty):
    """The first letters for a type"""
    if ty[0] == "array":
        return "a"
    name = ty[1].upper()
    if name in ENUMS:
        return "e"
    if name in PREFIX:
        return PREFIX[name]
    return {"E_": "e", "ST": "st", "I_": "ip"}.get(name[:2], "fb") if not name.startswith("STRING") else "s"


def kind_of(d, home):
    """The letters in front of the _, from the declaration. home: PROGRAM, FUNCTION, METHOD, ..."""
    if d.section in ("input", "output", "inout"):
        return {"input": "i_", "output": "q_", "inout": "iq_"}[d.section]
    if d.section in ("global", "external"):
        return "g_"
    if d.addr and d.addr[1].upper() in "IQ":
        return {"I": "i_", "Q": "q_"}[d.addr[1].upper()]
    if d.temp or home not in ("PROGRAM", "FUNCTION_BLOCK") and not d.static:
        return "t_"                                    # functions and methods forget their VAR
    return "s_"


def name_faults(pou, types, home=None):
    home = home or pou.kind
    for d in pou.decls:
        ty = types.get(d.type[1].upper(), d.type) if d.type[0] == "named" else d.type
        first = "c" if d.const else kind_of(d, home) + wanted(ty)
        if not re.match(rf"{first}[A-Z0-9]", d.text):
            yield f"{pou.text}: {d.text} should begin with {first}"
    temporary = {d.name for d in pou.decls if not d.const and kind_of(d, home) == "t_"}
    for n in sorted(read_too_early(pou.body or [], temporary)):
        yield f"{pou.text}: the temporary variable {n} is read before it gets a value"
    for m in getattr(pou, "members", None) or []:
        for part in [m] if m.k == "method" else [x for x in (m.get, m.set) if x]:
            part.text = f"{pou.text}.{m.text}"
            yield from name_faults(part, types, "METHOD")


def nodes(x):
    if isinstance(x, (list, tuple)):
        for y in x:
            yield from nodes(y)
    elif hasattr(x, "k"):
        yield x


def read_too_early(body, names):
    """The names that are read although not every way to that place has written them"""
    bad = set()

    def reads(x, done):
        for n in nodes(x):
            if n.k == "var" and n.name in names - done:
                bad.add(n.name)
            reads(list(vars(n).values()), done)

    def run(statements, done):
        done = set(done)
        for n in statements or []:
            if n.k == "assign":
                reads(n.expr, done)
                if n.target.k == "var":
                    done.add(n.target.name)
                else:
                    reads(n.target, done)
            elif n.k in ("if", "case"):
                if n.k == "case":
                    reads(n.expr, done)
                ways = []
                for condition, block in n.branches:
                    reads(condition, done)
                    ways.append(run(block, done))
                done = set.intersection(*ways, run(n.else_, done))
            elif n.k == "for":
                reads([n.start, n.end, n.step], done)
                done.add(n.var.name)
                run(n.body, done)
            elif n.k == "while":
                reads(n.cond, done)
                run(n.body, done)
            elif n.k == "repeat":
                done = run(n.body, done)
                reads(n.cond, done)
            else:
                reads(n, done)
        return done
    run(body, set())
    return bad


def signal_faults(pou, text):
    """text: from the keyword to the end of the block"""
    toks = [t for t in lex(text) if t.kind != "eof"]
    body_from = max((i for i, t in enumerate(toks) if t.u == "END_VAR"), default=0) + 1
    for i, t in enumerate(toks):                       # methods and properties have their own variables
        if t.u in ("METHOD", "PROPERTY"):
            body_from = max(j for j, x in enumerate(toks) if x.u in ("END_METHOD", "END_PROPERTY")) + 1
            break
    body = toks[body_from:]
    declared = {d.text.upper(): d for d in pou.decls}
    inputs = {n for n, d in declared.items() if not d.const and kind_of(d, pou.kind) == "i_"}
    outputs = {n for n, d in declared.items() if not d.const and kind_of(d, pou.kind) == "q_"}
    writes, reads = {}, {}
    for i, t in enumerate(body):
        if t.kind != "id" or t.u not in inputs | outputs or (i and body[i - 1].u == "."):
            continue
        j = i + 1
        while j < len(body) and body[j].u == "[":      # over the index of a list
            j = next(k for k in range(j, len(body)) if body[k].u == "]") + 1
        follows = body[j].u if j < len(body) else ""
        if follows == ":=" and i and body[i - 1].u in ("(", ","):
            continue                                   # the pin of a call, not our variable
        write = follows == ":=" or (i and body[i - 1].u == "=>")
        (writes if write else reads).setdefault(t.u, []).append((i, body[i - 2].u if i > 1 else ""))
    mark = text.find("// Write the outputs")
    for n in inputs:
        name = declared[n].text
        if n in writes:
            yield f"{pou.name}: the input {name} is written"
        if pou.kind != "FUNCTION" and any(before not in ("T" + n[1:], "S" + n[1:]) for _, before in reads.get(n, [])):
            yield f"{pou.name}: the input {name} is used without its copy"
    for n in outputs:
        name = declared[n].text
        if n in reads:
            yield f"{pou.name}: the output {name} is read"
        if len(writes.get(n, [])) != 1:
            yield f"{pou.name}: the output {name} is written {len(writes.get(n, []))} times"
        elif mark < 0 or not re.search(rf"^{name}(\[[^\]]*\])?\s*:=", text[mark:], flags=re.M):
            yield f"{pou.name}: the output {name} is not written at the end"
    if pou.kind == "FUNCTION":
        own = [t for i, t in enumerate(body) if t.u == pou.name.upper() and not (i and body[i - 1].u == ".")]
        if len(own) != 1:
            yield f"{pou.name}: the result is used {len(own)} times"


def faults(code):
    """Everything in this text that breaks the rules"""
    out = []
    code = re.sub(r"^[ \t]*CONFIGURATION\b.*?^[ \t]*END_CONFIGURATION", "", code, flags=re.S | re.M)
    pieces = list(re.finditer(UNIT, code, flags=re.S | re.M))
    types = {}
    for x in pieces:
        if x[1] == "TYPE":
            unit = parse_st(x[0])
            types |= {t.name.upper(): t.type for t in unit["types"] if hasattr(t, "type")}
            out += [f"{n} should begin with E_" for n in (e.name for e in unit["enums"]) if not n.startswith("E_")]
            out += [f"{t.text} should begin with {p}" for t in unit["types"] for p in ("ST_" if hasattr(t, "fields") else "T_",)
                    if not t.text.startswith(p)]
    for x in re.finditer(r"^[ \t]*VAR_GLOBAL\b.*?^[ \t]*END_VAR\b", code, flags=re.S | re.M):
        out += [f"{d.text} should begin with g_" for d in parse_st(x[0])["globals"] if not d.const and not d.text.startswith("g_")]
    for x in pieces:
        if x[1] == "INTERFACE":
            for m in parse_st(x[0])["interfaces"][0].members:
                if m.k == "method":
                    m.body = None
                    out += name_faults(m, types, "METHOD")
        if x[1] in ("TYPE", "INTERFACE"):
            continue
        pou = parse_st(x[0])["pous"][0]
        spelled = re.match(r"\s*\w+\s+(?:PUBLIC\s+|FINAL\s+|ABSTRACT\s+)*(\w+)", x[0])[1]
        if x[1] in KIND and not spelled.startswith(KIND[x[1]]):
            out.append(f"{spelled} should begin with {KIND[x[1]]}")
        out += [*name_faults(pou, types), *signal_faults(pou, x[0])]
    return out


def fences(path, kind):
    return re.findall(rf"^```{kind}[^\n]*\n(.*?)^```", path.read_text(encoding="utf-8"), flags=re.S | re.M)


class Rules(unittest.TestCase):
    def check(self, name, code):
        with self.subTest(name):
            self.assertEqual(faults(code), [])

    def test_the_check_finds_every_fault(self):
        good = ("FUNCTION_BLOCK FB_A\nVAR_INPUT\n    i_bIn : BOOL;\nEND_VAR\nVAR_OUTPUT\n    q_nOut : INT;\nEND_VAR\nVAR\n    s_nOut : INT;\nEND_VAR\n"
                "VAR_TEMP\n    t_bIn : BOOL;\nEND_VAR\nt_bIn := i_bIn;\nIF t_bIn THEN\n    s_nOut := s_nOut + 1;\nEND_IF;\n"
                "// Write the outputs\nq_nOut := s_nOut;\nEND_FUNCTION_BLOCK")
        self.assertEqual(faults(good), [])
        for old, new, text in (("FB_A", "Counter", "should begin with FB_"), ("i_bIn", "i_In", "i_In should begin with i_b"), ("i_bIn", "bIn", "bIn should begin with i_b"),
                               ("VAR_TEMP", "VAR", "t_bIn should begin with s_b"), ("    s_nOut : INT;\nEND_VAR\nVAR_TEMP\n", "END_VAR\nVAR_TEMP\n    s_nOut : INT;\n", "s_nOut should begin with t_n"),
                               ("s_nOut", "t_nOut", "t_nOut should begin with s_n"), ("t_bIn := i_bIn;\n", "", "T_BIN is read before it gets a value"),
                               ("IF t_bIn", "IF i_bIn", "without its copy"), ("s_nOut + 1", "q_nOut + 1", "q_nOut is read"), ("s_nOut := s_nOut + 1", "q_nOut := 5", "written 2 times"),
                               ("s_nOut := s_nOut + 1", "i_bIn := FALSE", "i_bIn is written"), ("// Write the outputs\n", "", "not written at the end")):
            with self.subTest(text):
                self.assertIn(text, "; ".join(faults(good.replace(old, new))))
        method = "FUNCTION_BLOCK FB_A\nMETHOD Go : BOOL\nVAR\n    s_bA : BOOL;\nEND_VAR\ns_bA := TRUE;\nGo := s_bA;\nEND_METHOD\nEND_FUNCTION_BLOCK"
        self.assertEqual(faults(method), ["FB_A.Go: s_bA should begin with t_b"])

    def test_examples(self):
        books = sorted((helpers.ROOT / "notebooks").glob("[0-9]*.ipynb"))
        self.assertGreaterEqual(len(books), 22)
        for b in books:
            cells = json.loads(b.read_text(encoding="utf-8"))["cells"]
            code = "\n".join("".join(c["source"]) for c in cells if c["cell_type"] == "code" and not re.search("FB_New|F_New", "".join(c["source"])))
            self.check(b.name, code)

    def test_saved_blocks_wiki_and_guide(self):
        for p in sorted((helpers.ROOT / "notebooks" / "plc-library").glob("FB_MotorStarter/*.st")):
            self.check(p.name, p.read_text(encoding="utf-8"))
        for p in sorted((helpers.ROOT / "wiki").glob("*.md")):
            for i, code in enumerate(fences(p, "st")):
                self.check(f"{p.name} {i}", code)
        for i, code in enumerate(fences(helpers.ROOT / "docs" / "create-a-dashboard.md", "pascal")):
            self.check(f"guide {i}", code)

    def test_tcunit_tests(self):
        for p in sorted((helpers.ROOT / "tests" / "tcunit").glob("*.st")):
            self.check(p.name, p.read_text(encoding="utf-8").replace(" EXTENDS TcUnit.FB_TestSuite", "").replace("TcUnit.RUN();", ""))

    def test_templates(self):
        schema = json.loads((helpers.ROOT / "src/plc_notebook/labextension/schemas/plc-notebook/templates.json").read_text(encoding="utf-8"))
        for t in schema["properties"]["templates"]["default"]:
            self.check(t["id"], t["code"].replace("${name}", t.get("unitName", t["name"])))

    def test_library_examples(self):
        for name, (_, _, example) in BLOCKS.items():
            var, code = example.split(" | ")
            cut = [m.start() for m in re.finditer(r"^q_\w+ :=", code, flags=re.M) if not code[:m.start()].rstrip().endswith("THEN")]
            at = cut[0] if cut else len(code)
            self.check(name, _program([v + ";" for v in re.split(r";(?=\s|$)", var) if v.strip()], code[:at] + "\n// Write the outputs\n" + code[at:]))


if __name__ == "__main__":
    unittest.main()

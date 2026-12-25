"""Compiler: Structured Text syntax tree -> Python source."""
import re

from . import motion
from .library import BUILTINS, OPERATORS, PARAMETERS, PIN_ALIASES, PRIM_ALL, PRIM_INT, STD_FBS, _f32, pyname
from .parser import Node, STCompileError, STError, parse_st

# ════════════════════════════════════════════════════════════════════════════
#  Compiler:  Structured Text AST  ->  Python source
#
#  Each PROGRAM / FUNCTION_BLOCK becomes a Python class, each FUNCTION a Python
#  function, VAR_GLOBAL a namespace object.  A line map records which generated
#  line came from which ST line so run-time faults can be reported against ST.
# ════════════════════════════════════════════════════════════════════════════
class Sym:
    __slots__ = ("name", "py", "type", "kind", "const", "addr", "init", "line", "text", "retain", "static",
                 "temp", "edge")

    def __init__(self, name, type, kind, const=False, addr=None, init=None, line=0, text=None, retain=False, static=False,
                 temp=False, edge=None):
        self.name, self.py, self.type, self.kind = name, pyname(name), type, kind
        self.const, self.addr, self.init, self.line = const, addr, init, line
        self.text, self.retain, self.static = text or name, retain, static
        self.temp, self.edge = temp, edge


# A resolved type is a tuple:
#   ("prim", name [, STRING length or None, start value])   ("enum", name [, start value])   ("struct", name [, start value])
#   ("array", low, high, element type [, start value])      ("fb", name)                     ("itf", name)
# Start values are code; a type has one of its own if it was declared with one: TYPE Speed : INT := 5; END_TYPE
DATES = {"DATE": "date", "TOD": "tod", "DT": "dt"}
SMALL = ("prim", "enum", "itf")             # handed over by value; arrays and structures by reference


def bare(t):
    """The type without start value and string length, to compare types."""
    if t is None or t[0] in ("fb", "itf"):
        return t
    return ("array", t[1], t[2], bare(t[3])) if t[0] == "array" else t[:2]


def start_of(t):
    n = {"array": 4, "prim": 3}.get(t[0], 2)
    return t[n] if len(t) > n else None


def with_start(t, code):
    if t[0] == "prim":
        return ("prim", t[1], t[2] if len(t) > 2 else None, code)
    return t[:4 if t[0] == "array" else 2] + (code,)


def mask_of(t):
    """All bits of an unsigned or bit type, otherwise None."""
    return PRIM_INT[t[1]][1] if t and t[0] == "prim" and t[1] in PRIM_INT and PRIM_INT[t[1]][0] == 0 else None


def wider(a, b):
    """Type of a calculation with values of type a and b; None is an untyped literal."""
    if a is None or b is None:
        return bare(a or b)
    if a[0] != "prim" or b[0] != "prim":
        return None
    order = [n for n in PRIM_INT] + ["REAL", "LREAL"]
    if a[1] in order and b[1] in order:
        size = lambda n: (n in ("REAL", "LREAL"), n == "LREAL" or n in PRIM_INT and PRIM_INT[n][1] - PRIM_INT[n][0])
        return bare(max(a, b, key=lambda t: size(t[1])))
    return bare(a) if a[1] == b[1] else None


def tkind(t):
    """Coarse kind of a type, used for light type-checking and operator selection."""
    if t is None:
        return "unk"
    c = t[0]
    if c == "prim":
        n = t[1]
        if n == "BOOL": return "bool"
        if n in PRIM_INT: return "int"
        if n in ("REAL", "LREAL"): return "real"
        if n in ("TIME", "LTIME"): return "time"
        if n == "STRING": return "str"
        if n in DATES: return DATES[n]
    if c == "enum":
        return "int"
    return "obj"


def tstr(t):
    c = t[0]
    if c == "prim": return t[1]
    if c == "enum": return "ENUM:" + t[1]
    if c == "fb": return "FB:" + t[1]
    if c == "itf": return "ITF:" + t[1]
    if c == "struct": return "ST:" + t[1]
    return "ARRAY"


def tdisp(t, kind):
    if t is not None:
        return "ARRAY" if t[0] == "array" else t[1]
    return {"bool": "BOOL", "int": "INT", "real": "REAL", "time": "TIME", "str": "STRING",
            "date": "DATE", "tod": "TIME_OF_DAY", "dt": "DATE_AND_TIME"}.get(kind, kind)


class Scope:
    def __init__(self, kind, name, syms=None, fb=None, outer=None):
        self.kind, self.name, self.syms = kind, name, syms or {}
        self.fb = fb                    # function block whose methods and properties are visible by name
        self.outer = outer or {}        # inside a method: the variables of its function block
        self.setter = None              # inside SET: the name that holds the new value
        self.owner = fb or name         # whose code this is
        self.result = ""                # inside a function or method: code of the value it returns


class Compiler:
    def __init__(self, unit, src):
        self.unit, self.src = unit, src
        self.errors = []
        self.lines = []                 # (indent, text, st_line)
        self.ind, self.cur, self.tmp = 0, 0, 0
        self.enums, self.enum_consts = {}, {}
        self.fb_sigs, self.funcs, self.itfs = {}, {}, {}
        self.global_syms = {}
        self.scope = None
        self.io = []
        self.prog_names, self.fb_names = [], set(STD_FBS)
        self.types, self.structs = {}, {}           # names from TYPE that are no enumerations: node; elements
        self.resolving = []
        self.warnings, self.said = [], set()       # (line, text)
        self.nodes, self.abstract, self.is_base = {}, set(), set()      # function blocks of the user; names

    # ── infrastructure ───────────────────────────────────────────────────
    def err(self, msg, line=0, col=0, code="C0018"):
        self.errors.append((line, col, code, msg))

    def warn(self, msg, line, once=None):
        """once: say it only one time for this"""
        if once is None or once not in self.said:
            self.said.add(once)
            self.warnings.append((line, msg))

    def emit(self, text, line=None):
        self.lines.append((self.ind, text, line if line is not None else self.cur))

    class _Indent:
        def __init__(s, c): s.c = c
        def __enter__(s): s.c.ind += 1
        def __exit__(s, *a): s.c.ind -= 1

    def indent(self):
        return Compiler._Indent(self)

    def block(self, body):
        with self.indent():
            n1 = len(self.lines)
            for s in body:
                self.stmt(s)
            if len(self.lines) == n1:
                self.emit("pass")

    # ── types & symbols ──────────────────────────────────────────────────
    def resolve_type(self, tn, line):
        if tn[0] == "array":
            if tn[2] < tn[1]:
                self.err(f"Array upper bound {tn[2]} is below lower bound {tn[1]}", line, code="C0045")
            el = self.resolve_type(tn[3], line)
            return ("array", tn[1], tn[2], el)
        if len(tn) == 4:                                    # subrange
            if tn[1] not in PRIM_INT:
                self.err(f"A range such as ({tn[2]}..{tn[3]}) needs an integer type", line, code="C0045")
            elif not PRIM_INT[tn[1]][0] <= tn[2] <= tn[3] <= PRIM_INT[tn[1]][1]:
                self.err(f"The range {tn[2]}..{tn[3]} does not fit into {tn[1]}", line, code="C0045")
            return ("prim", tn[1], None, str(tn[2]) if tn[2] > 0 or tn[3] < 0 else None)
        if len(tn) == 3:
            return ("prim", "STRING", tn[2], None)
        name = tn[1]
        if name in PRIM_ALL: return ("prim", name)
        if name in self.enums: return ("enum", name)
        if name in self.fb_names: return ("fb", name)
        if name in self.itfs: return ("itf", name)
        if name in self.structs: return ("struct", name)
        if name in self.types:
            node = self.types[name]
            if name in self.resolving:
                self.err(f"Type '{node.text}' contains itself", node.line, code="C0045")
                return ("prim", "INT")
            self.resolving.append(name)
            ty = self.resolve_type(node.type, node.line)
            if node.init is not None:
                ty = with_start(ty, self.init_value(ty, node.init, node.text, node.line))
            self.resolving.pop()
            return ty
        self.err(f"Unknown type '{name}'", line, code="C0040")
        return ("prim", "INT")

    def make_syms(self, decls, scope_kind):
        syms = {}
        for d in decls:
            if d.name in syms:
                self.err(f"Duplicate identifier '{d.text}'", d.line, code="C0021")
            ty = self.resolve_type(d.type, d.line)
            if d.section == "external":                     # the variable itself is in VAR_GLOBAL
                g = self.global_syms.get(d.name)
                if g is None:
                    self.err(f"There is no VAR_GLOBAL '{d.text}'", d.line, code="C0018")
                elif bare(g.type) != bare(ty):
                    self.err(f"'{d.text}' is {tdisp(g.type, '')} in VAR_GLOBAL, not {tdisp(ty, '')}", d.line, code="C0032")
                continue
            inner = ty
            while inner[0] == "array":
                inner = inner[3]
            if inner[0] == "fb" and inner[1] in self.abstract and d.section != "inout":
                self.err(f"'{self.nodes[inner[1]].text}' is ABSTRACT, so there can be no '{d.text}' of it. Use a block that extends it",
                         d.line, code="C0040")
            kind = "global" if scope_kind == "global" else d.section
            if d.const:
                kind = "global" if scope_kind == "global" else kind
            if d.addr and ty[0] != "prim":
                self.err("Direct addresses (AT) are only allowed on simple types", d.line)
            syms[d.name] = Sym(d.name, ty, kind, const=d.const, addr=d.addr, init=d.init, line=d.line,
                               text=d.text, retain=d.retain, static=d.static, temp=d.temp, edge=d.edge)
        return syms

    def lookup(self, name):
        if self.scope is not None and name in self.scope.syms:
            return self.scope.syms[name]
        if self.scope is not None and name in self.scope.outer:
            return self.scope.outer[name]
        return self.global_syms.get(name)

    def ref(self, sym):
        if sym.kind == "global":
            return f"_G.{sym.py}"
        if self.scope.kind == "func" and self.scope.syms.get(sym.name) is sym:
            return f"_G.{sym.py}" if sym.static else sym.py
        return f"self.{sym.py}"

    # default / initial values
    def default_code(self, t):
        c = t[0]
        if start_of(t) is not None:
            return start_of(t)
        if c == "prim":
            n = t[1]
            if n in DATES: return "0"
            if n == "BOOL": return "False"
            if n in PRIM_INT or n in ("TIME", "LTIME"): return "0"
            if n in ("REAL", "LREAL"): return "0.0"
            return "''"
        if c == "enum":
            return str(self.enums[t[1]]["__first__"])
        if c == "fb":
            return f"FB_{t[1]}(_rt)" if t[1] not in self.abstract else "None"
        if c == "itf":
            return "None"
        if c == "struct":
            return f"ST_{t[1]}(_rt)"
        return f"PLCArray({t[1]}, {t[2]}, [], {tstr(t[3])!r}, lambda: {self.default_code(t[3])})"

    def init_code(self, sym):
        if sym.init is None:
            return self.default_code(sym.type)
        return self.init_value(sym.type, sym.init, sym.text, sym.line)

    def init_value(self, t, init, text, line):
        """Code for the start value init of something with type t."""
        if t[0] == "array":
            if init.k != "arrinit":
                self.err(f"'{text}' is an array and needs an initialiser like [1, 2, 3]", line)
                return self.default_code(t)
            items, el, size = init.items, t[3], t[2] - t[1] + 1
            if el[0] == "array" and items and all(i.k != "arrinit" for i in items):       # [1, 2, 3, 4] for [1..2, 1..2]
                step = el[2] - el[1] + 1
                while el[3][0] == "array":
                    el = el[3]
                    step *= el[2] - el[1] + 1
                items = [Node("arrinit", line, items=items[i:i + step]) for i in range(0, len(items), step)]
            if len(items) > size:
                self.err(f"Too many initial values for array '{text}'", line)
            items = [self.init_value(t[3], i, text, line) for i in items]
            return (f"PLCArray({t[1]}, {t[2]}, [{', '.join(items)}], {tstr(t[3])!r}, "
                    f"lambda: {self.default_code(t[3])})")
        if t[0] == "struct":
            if init.k != "structinit":
                self.err(f"'{text}' is a structure and needs start values like (x := 1, y := 2)", line)
                return self.default_code(t)
            fields, values = self.structs[t[1]]["fields"], []
            for name, value in init.fields:
                f = fields.get(name.u)
                if f is None:
                    self.err(f"'{name.text}' is not an element of '{self.structs[t[1]]['text']}'", name.line, name.col, "C0040")
                    continue
                values.append(f"{f.py}={self.init_value(f.type, value, name.text, line)}")
            return f"{self.default_code(t[:2])}.init({', '.join(values)})"
        if t[0] == "fb":
            self.err(f"Function block instance '{text}' cannot have an initial value", line)
            return self.default_code(t)
        if t[0] == "itf":
            self.err(f"Assign interface variable '{text}' in the program code", line)
            return self.default_code(t)
        if init.k in ("arrinit", "structinit"):
            self.err(f"'{text}' is not {'an array' if init.k == 'arrinit' else 'a structure'}", line)
            return self.default_code(t)
        c, k, ty = self.expr(init)
        self.check_assign(t, k, ty, line)
        return self.coerce(c, k, t)

    # ── type checking & coercion ─────────────────────────────────────────
    def check_assign(self, tty, k, ety, line, what="assign"):
        tk = tkind(tty)
        if tty is None or k == "unk" and tk != "obj":
            return
        dates = ("date", "tod", "dt")
        bad = {"bool": ("int", "real", "time", "str", "obj", *dates),
               "int": ("real", "str", "bool", "time", "obj", *dates),
               "real": ("str", "bool", "time", "obj", *dates),
               "time": ("bool", "str", "real", "obj", *dates),
               "str": ("bool", "int", "real", "time", "obj", *dates),
               "obj": ("bool", "int", "real", "time", "str", *dates)}.get(tk) or \
            [x for x in ("bool", "int", "real", "time", "str", "obj", *dates) if x != tk]
        if k in bad or tk == "obj" and tty[0] == "struct" and bare(ety) != bare(tty):
            self.err(f"Cannot convert type '{tdisp(ety, k)}' to type '{tdisp(tty, tk)}'", line, code="C0032")
        elif tk == "obj" and tty[0] == "array":
            if not (ety and ety[0] == "array"):
                self.err("Cannot assign to an array / function block as a whole", line, code="C0032")
            elif tty[1] is not None and ety[2] - ety[1] != tty[2] - tty[1] or tkind(ety[3]) != tkind(tty[3]):
                self.err(f"The arrays do not fit together: [{ety[1]}..{ety[2]}] OF {tdisp(ety[3], '')} and "
                         f"[{tty[1]}..{tty[2]}] OF {tdisp(tty[3], '')}", line, code="C0032")

    def to_interface(self, tty, code, k, ety, line):
        """Code for a value that goes into an interface variable; checks that the block implements it."""
        if code == "0" and k == "int":
            return "None"
        if ety is not None and (ety == tty or ety[0] == "fb" and tty[1] in self.fb_sigs[ety[1]].get("implements", ())
                                or ety[0] == "itf" and tty[1] in self.itfs[ety[1]]["all"]):
            return code
        if ety is not None or k != "unk":
            self.err(f"'{tdisp(ety, k)}' does not implement interface '{self.itfs[tty[1]]['text']}'", line, code="C0032")
        return "None"

    # ── methods and properties ───────────────────────────────────────────
    def member_owner(self, n, table):
        """Find a method or property: -> (object code, entry) or None. table is 'methods' or 'props'."""
        if n.k == "var":
            fb = self.scope.fb
            if fb and self.lookup(n.name) is None and n.name in self.fb_sigs[fb].get(table, {}):
                return "self", self.reachable(self.fb_sigs[fb][table][n.name], n)
            return None
        if n.k != "member" or (n.obj.k == "var" and n.obj.name in self.enums and not self.lookup(n.obj.name)):
            return None
        errors = len(self.errors)
        code, _, ty, _ = self.designator(n.obj)
        if n.obj.k == "self" and n.obj.base and ty is not None:
            code = f"super(FB_{self.scope.fb}, self)"
        if ty is None or ty[0] not in ("fb", "itf"):
            del self.errors[errors:]            # reported by the ordinary lookup that follows
            return None
        sig = self.itfs[ty[1]] if ty[0] == "itf" else self.fb_sigs[ty[1]]
        entry = sig.get(table, {}).get(n.name)
        if entry is None:
            del self.errors[errors:]
            return None
        self.reachable(entry, n)
        if entry["abstract"] and code.startswith("super("):
            self.err(f"'{entry['text']}' is ABSTRACT in '{sig['text']}' and has no code there", n.line, n.col, "C0040")
        return (f"_itf({code}, {getattr(n.obj, 'text', 'interface')!r})" if ty[0] == "itf" else code), entry

    def reachable(self, entry, n):
        """Checks PRIVATE (only this block) and PROTECTED (also the blocks that extend it)."""
        owner, here, access = entry["owner"], self.scope.fb, entry["access"]
        if access == "PRIVATE" and here != owner or access == "PROTECTED" and not (self.extends(here, owner) or self.extends(owner, here)):
            self.err(f"'{entry['text']}' is {access} in '{self.nodes[owner].text}'", n.line, n.col, "C0040")
        return entry

    def extends(self, name, base):
        """Is the function block name the same as base, or built on it?"""
        while name is not None and name != base:
            name = self.fb_sigs.get(name, {}).get("base")
        return name is not None

    def property_read(self, n):
        hit = self.member_owner(n, "props")
        if hit is None:
            return None
        obj, p = hit
        if not p["get"]:
            self.err(f"Property '{p['text']}' has no GET, so it cannot be read", n.line, n.col, "C0040")
        # The constant marker makes every kind of write except ':=' an error.
        marker = Sym(p["name"], p["type"], "property", const=True, text=p["text"])
        return f"{obj}.get_{p['name'].lower()}()", tkind(p["type"]), p["type"], marker

    def need_bool(self, k, ty, line):
        if k not in ("bool", "unk"):
            self.err(f"Cannot convert type '{tdisp(ty, k)}' to type 'BOOL' (a condition must be BOOL)", line, code="C0032")

    def coerce(self, code, kind, ty):
        if ty is None:
            return code
        c = ty[0]
        if c == "prim":
            n = ty[1]
            lit = re.fullmatch(r"-?\d+(\.\d+)?(e[+-]?\d+)?", code)
            if n == "BOOL":
                return code if kind == "bool" else f"bool({code})"
            if n in PRIM_INT:
                if lit and "." not in code and "e" not in code:
                    lo, hi = PRIM_INT[n]
                    if lo <= int(code) <= hi:
                        return code
                return f"_cv_{n}({code})"
            if n == "REAL":
                return repr(_f32(float(code))) if lit else f"_f32({code})"
            if n == "LREAL":
                return repr(float(code)) if lit else f"float({code})"
            if n in ("TIME", "LTIME"):
                return code if kind in ("time", "int") else f"_cv_TIME({code})"
            if n == "STRING" and len(ty) > 2 and ty[2]:
                return f"{code}[:{ty[2]}]"
            return code
        if c in ("array", "struct"):
            return f"{code}.copy()"
        return code

    # ── designators (variables, members, array elements) ─────────────────
    def designator(self, n):
        """-> (code, kind, type, base_symbol)"""
        prop = self.property_read(n)
        if prop:
            return prop
        if n.k == "self":
            fb = self.scope.fb
            base = self.fb_sigs[fb]["base"] if fb else None
            if fb is None or n.base and base is None:
                self.err(f"{n.text} exists only in a FUNCTION_BLOCK" + (" that EXTENDS another one" if n.base else ""), n.line, n.col, "C0018")
                return "0", "unk", None, None
            return "self", "obj", ("fb", base if n.base else fb), None
        if n.k == "var":
            sym = self.lookup(n.name)
            if sym:
                return self.ref(sym), tkind(sym.type), sym.type, sym
            if n.name in self.enum_consts:
                en, val = self.enum_consts[n.name]
                if val is None:
                    self.err(f"'{n.text}' is in more than one enumeration. Write {en}#{n.name}", n.line, getattr(n, "col", 0), "C0018")
                    return "0", "unk", None, None
                return str(val), "int", ("enum", en), None
            if n.name in self.prog_names:
                return f"_progs[{n.name!r}]", "obj", ("fb", n.name), None
            self.err(f"Unknown identifier '{n.text}'", n.line, getattr(n, "col", 0), "C0018")
            return "0", "unk", None, None
        if n.k == "member":
            o = n.obj
            only = getattr(n, "enum_only", False)
            if only and o.name not in self.enums:
                self.err(f"Unknown enumeration '{o.text}'", n.line, o.col, "C0040")
                return "0", "unk", None, None
            if o.k == "var" and o.name in self.enums and (only or not self.lookup(o.name)):
                val = self.enums[o.name].get(n.name)
                if val is None:
                    self.err(f"'{n.text}' is not a member of enumeration '{o.text}'", n.line, n.col)
                    return "0", "int", None, None
                return str(val), "int", ("enum", o.name), None
            code, kind, ty, base = self.designator(o)
            if ty is None:
                return "0", "unk", None, None
            if ty[0] == "itf":
                self.err(f"Interface '{self.itfs[ty[1]]['text']}' has no property '{n.text}'", n.line, n.col, "C0040")
                return "0", "unk", None, None
            if ty[0] == "struct":
                f = self.structs[ty[1]]["fields"].get(n.name)
                if f is None:
                    self.err(f"'{n.text}' is not an element of '{self.structs[ty[1]]['text']}'", n.line, n.col, "C0040")
                    return "0", "unk", None, None
                return f"{code}.{f.py}", tkind(f.type), f.type, base
            if ty[0] != "fb":
                self.err(f"'{o.text if o.k == 'var' else 'expression'}' has no members (it is not a "
                         f"function block, program or structure)", n.line, n.col, "C0040")
                return "0", "unk", None, None
            sig = self.fb_sigs[ty[1]]
            if o.k == "self" and n.name in sig["syms"]:              # THIS^.x is also a variable inside the block
                sym = sig["syms"][n.name]
                if o.base and self.fb_sigs[self.scope.fb]["syms"].get(n.name) is not sym:
                    self.err(f"'{n.text}' is a VAR_TEMP of '{sig['text']}'. It cannot be used here, because this block has its own '{n.text}'",
                             n.line, n.col, "C0018")
                return f"self.{sym.py}", tkind(sym.type), sym.type, sym
            name = sig.get("alias", {}).get(n.name, n.name)
            m = sig["members"].get(name)
            if m is None or (sig["kind"] == "FUNCTION_BLOCK" and name not in sig["public"]):
                self.err(f"'{n.text}' is not an input/output of '{ty[1]}'", n.line, n.col, "C0040")
                return "0", "unk", None, None
            return f"{code}.{pyname(name)}", tkind(m), m, base
        if n.k == "index":
            code, kind, ty, base = self.designator(n.obj)
            if ty is None:
                return "0", "unk", None, None
            for i in n.idx:
                if ty[0] != "array":
                    self.err("Index operator applied to something that is not an array" if i is n.idx[0] else
                             "More indices than the array has dimensions", n.line, n.col)
                    return "0", "unk", None, None
                keep, self.captured = self.captured, None
                ic, ik, ity = self.expr(i)
                self.captured = keep
                if ik not in ("int", "unk"):
                    self.err(f"Array index must be an integer, not {tdisp(ity, ik)}", n.line)
                if keep is not None and not re.fullmatch(r"-?\d+", ic):
                    keep.append(f"({(t := self.temp())} := {ic})")
                    ic = t
                code, ty = f"{code}[{ic}]", ty[3]
            return code, tkind(ty), ty, base
        self.err("Invalid target", n.line)
        return "0", "unk", None, None

    captured = None

    def temp(self):
        self.tmp += 1
        return f"_t{self.tmp}"

    def place(self, n, what):
        """A variable that a call writes to -> (code before the call, code, kind, type, write(value) -> code).

        Array indices are calculated once, before the call, so that the value goes back where it came from."""
        if n.k not in ("var", "member", "index", "self"):
            self.err(f"{what} needs a variable, not a value", n.line, code="C0032")
            return [], "0", "unk", None, lambda v: v
        keep, self.captured = self.captured, []
        code, kind, ty, base = self.designator(n)
        before, self.captured = self.captured, keep
        if ty is not None and (base.const if base is not None else re.fullmatch(r"-?\d+", code)):
            self.err(f"{what} needs a variable that can be written, not '{getattr(n, 'text', 'this')}'", n.line, code="C0032")
        self.no_input(base, n.line)

        def write(value):
            if ty is None:
                return value
            if ty[0] not in SMALL:
                return f"{code}.assign({value})"
            if code[-1] == "]":
                i = code.rindex("[")
                return f"{code[:i]}.__setitem__({code[i + 1:-1]}, {value})"
            if "." in code:
                owner, attr = code.rsplit(".", 1)
                return f"setattr({owner}, {attr!r}, {value})"
            return f"({code} := {value})"
        return before, code, kind, ty, write

    def no_input(self, sym, line):
        """An input belongs to the caller or to the machine: warn if the program writes to it."""
        if sym is None or sym.type[0] in ("fb", "itf") or sym.name == self.scope.setter:
            return
        if sym.kind == "input" or sym.addr and sym.addr.startswith("%I"):
            self.warn(f"The input '{sym.text}' is overwritten here. Copy it into a variable of your own first and change only the copy",
                      line, once=(self.scope.owner, sym.name))

    # ── expressions ──────────────────────────────────────────────────────
    def expr(self, n):
        """-> (python_code, kind, type)"""
        k = n.k
        if k == "num":
            if n.real:
                return repr(float(n.val)), "real", None
            return str(n.val), "int", None
        if k == "bool":
            return ("True" if n.val else "False"), "bool", ("prim", "BOOL")
        if k == "str":
            return repr(n.val), "str", ("prim", "STRING")
        if k == "time":
            return str(n.val), "time", ("prim", "TIME")
        if k == "date":
            return str(n.val), DATES[n.type], ("prim", n.type)
        if k == "typed":
            return self.typed(n)
        if k in ("var", "member", "index", "self"):
            c, kind, ty, _ = self.designator(n)
            return c, kind, ty
        if k == "call":
            return self.call_expr(n)
        if k == "unary":
            c, kind, ty = self.expr(n.e)
            if n.op == "neg":
                if kind in ("bool", "str"):
                    self.err(f"Operator '-' cannot be applied to {tdisp(ty, kind)}", n.line)
                return f"(-{c})", kind, ty
            if kind == "bool": return f"(not {c})", "bool", ty
            if kind == "int":
                mask = mask_of(ty)
                return (f"(~{c})" if mask is None else f"(~{c} & {mask})"), "int", bare(ty)
            if kind != "unk":
                self.err(f"Operator 'NOT' cannot be applied to {tdisp(ty, kind)}", n.line)
            return f"_not({c})", "unk", None
        if k == "bin":
            return self.binary(n)
        self.err(f"Unsupported expression ({k})", n.line)
        return "0", "unk", None

    def typed(self, n):
        """INT#5, WORD#16#00FF, BOOL#1"""
        ty, v = n.type, n.val
        t = ("prim", ty)
        kind = tkind(t)
        if ty not in PRIM_ALL:
            self.err(f"Unknown type '{n.text.split('#')[0]}'", n.line, n.col, "C0040")
        elif kind == "int" and type(v) is int:
            if not PRIM_INT[ty][0] <= v <= PRIM_INT[ty][1]:
                self.err(f"{n.text} is outside the range of {ty}", n.line, n.col, "C0032")
            return str(v), kind, t
        elif kind == "real" and type(v) in (int, float):
            return self.coerce(repr(float(v)), kind, t), kind, t
        elif kind == "bool" and v in (0, 1) and type(v) in (bool, int):
            return str(bool(v)), kind, t
        elif kind == "str" and isinstance(v, str):
            return repr(v), kind, t
        else:
            self.err(f"{n.text} is not a {ty} value", n.line, n.col, "C0032")
        return "0", "unk", None

    def binary(self, n):
        return self.operate(n.op, self.expr(n.l), self.expr(n.r), n)

    def operate(self, op, left, right, n):
        lc, lk, lt = left
        rc, rk, rt = right
        pyop = {"=": "==", "<>": "!="}.get(op, op)
        if op in ("=", "<>", "<", ">", "<=", ">="):
            if any((lk == x) != (rk == x) for x in ("str", "date", "tod", "dt")) and "unk" not in (lk, rk):
                self.err(f"Cannot compare {tdisp(lt, lk)} with {tdisp(rt, rk)}", n.line, n.col, "C0032")
            itf = next((t for t in (lt, rt) if t is not None and t[0] == "itf"), None)
            if itf and op in ("=", "<>"):        # itf <> 0, or: do both refer to the same block?
                a = self.to_interface(itf, lc, lk, lt, n.line)
                b = self.to_interface(itf, rc, rk, rt, n.line)
                return f"({a} {'is' if op == '=' else 'is not'} {b})", "bool", ("prim", "BOOL")
            if "obj" in (lk, rk):
                self.err("Function blocks, arrays and structures cannot be compared", n.line, n.col, "C0032")
            return f"({lc} {pyop} {rc})", "bool", ("prim", "BOOL")
        if op in ("AND", "OR", "XOR"):
            for kk, tt in ((lk, lt), (rk, rt)):
                if kk not in ("bool", "int", "unk"):
                    self.err(f"Operator '{op}' cannot be applied to {tdisp(tt, kk)}", n.line, n.col, "C0032")
            if lk == rk == "bool":
                if op == "XOR":
                    return f"({lc} != {rc})", "bool", ("prim", "BOOL")
                return f"({lc} {op.lower()} {rc})", "bool", ("prim", "BOOL")
            if "unk" in (lk, rk):
                return f"_{op.lower()}({lc}, {rc})", "unk", None
            sym = {"AND": "&", "OR": "|", "XOR": "^"}[op]
            return f"({lc} {sym} {rc})", "int", wider(lt, rt)
        # arithmetic
        days = ("date", "tod", "dt")
        if lk in days or rk in days:
            if op == "-" and lk == rk:
                return f"({lc} - {rc})", "time", ("prim", "TIME")
            if op in ("+", "-") and lk in ("tod", "dt") and rk == "time":
                return (f"(({lc} {op} {rc}) % 86400000)" if lk == "tod" else f"({lc} {op} {rc})"), lk, bare(lt)
            self.err(f"Operator '{op}' cannot be applied to {tdisp(lt, lk)} and {tdisp(rt, rk)}", n.line, n.col, "C0032")
            return "0", "unk", None
        for kk, tt in ((lk, lt), (rk, rt)):
            if kk in ("bool", "str", "obj"):
                self.err(f"Operator '{op}' cannot be applied to {tdisp(tt, kk)}", n.line, n.col, "C0032")
        if "real" in (lk, rk):
            res = "real"
        elif "time" in (lk, rk):
            res = "time"
        elif lk == rk == "int":
            res = "int"
        else:
            res = "unk"
        rty = wider(lt, rt) if lk == rk else bare(lt if lk == res else rt) if res != "unk" else None
        if op in ("+", "-", "*"):
            return f"({lc} {op} {rc})", res, rty
        if op == "/":
            fn = "_fdiv" if res == "real" else "_idiv" if (lk == rk == "int") else "_div"
            return f"{fn}({lc}, {rc})", res, rty
        if op == "MOD":
            return f"_mod({lc}, {rc})", ("int" if res != "unk" else "unk"), rty if res == "int" else None
        if op == "**":
            return f"_pow({lc}, {rc})", "real", None
        self.err(f"Unsupported operator {op}", n.line)
        return "0", "unk", None

    def call_expr(self, n):
        c = n.callee
        method = self.member_owner(c, "methods")
        if method:
            return self.user_func_call(n, method[1], f"{method[0]}.m_{method[1]['name'].lower()}")
        if c.k != "var":
            self.err("Only functions and methods can be called inside an expression", n.line)
            return "0", "unk", None
        name = c.name
        if name in self.funcs:
            return self.user_func_call(n, self.funcs[name])
        sym = self.lookup(name)
        if sym is not None or name in self.fb_names or name in self.prog_names:
            self.err(f"'{c.text}' is a function block/program: call it as a statement and read its outputs "
                     f"(e.g. inst(IN := x); y := inst.Q;)", n.line, getattr(c, "col", 0), "C0040")
            return "0", "unk", None
        long = name.replace("DATE_AND_TIME", "DT").replace("TIME_OF_DAY", "TOD").replace("WSTRING", "STRING")
        m = re.fullmatch(r"TIME_TO_(US|MS|S)", long)
        if m and len(n.args) == 1:                                                  # not in the standard, but common
            c, k, ty = self.expr(n.args[0][1])
            self.check_assign(("prim", "TIME"), k, ty, n.line)
            return {"US": (f"({c} * 1000)", "int", ("prim", "LINT")), "MS": (c, "int", ("prim", "LINT")),
                    "S": (f"({c} / 1000)", "real", ("prim", "LREAL"))}[m[1]]
        m = re.fullmatch(r"([A-Z]+)(_BCD)?_TO_(BCD_)?([A-Z]+)", long)
        if m and (m[2] or m[3]) and {m[1], m[4]} <= set(PRIM_INT) | {"BCD"}:         # WORD_BCD_TO_UINT, UINT_TO_BCD_WORD
            return self.bcd_call(n, m[1], m[4], to=bool(m[3]))
        m = re.fullmatch(r"([A-Z0-9]+)_TRUNC_([A-Z0-9]+)", long)
        if m and m[1] in ("REAL", "LREAL") and m[2] in PRIM_INT and len(n.args) == 1:
            c, k, ty = self.expr(n.args[0][1])
            self.check_assign(("prim", "LREAL"), k, ty, n.line)
            return f"_cv_{m[2]}(_bf_TRUNC({c}))", "int", ("prim", m[2])
        m = re.fullmatch(r"([A-Z0-9]+?)_TO_([A-Z0-9]+)", long) or re.fullmatch(r"()TO_([A-Z0-9]+)", long)
        if m and m.group(2) in PRIM_ALL and (m.group(1) == "" or m.group(1) in PRIM_ALL):
            return self.conv_call(n, m.group(1) or None, m.group(2))
        m = re.fullmatch(r"(ADD|SUB|MUL|DIV)_(?:TIME|(?:TOD|DT|DATE)_(?:TIME|TOD|DT|DATE))", long)
        if m:
            return self.builtin_call(n, m[1])
        if name in BUILTINS:
            return self.builtin_call(n, name)
        self.err(f"Unknown function '{c.text}'", n.line, getattr(c, "col", 0), "C0018")
        return "0", "unk", None

    def in_order(self, n, name):
        """The inputs of a built-in function in the order of their position, also if they are given by name."""
        params = PARAMETERS[name]
        fixed = [p for p in params if not p.endswith("...")]
        many = next((re.match(r"([A-Z]+)(\d)", p) for p in params if p.endswith("...")), None)
        found = {}
        for i, (an, e, out) in enumerate(n.args):
            if out:
                self.err(f"'{name}' has no output for '=>'", n.line, code="C0032")
                return None
            if an is None:
                at = i
            elif an in fixed:
                at = fixed.index(an)
            elif many and (m := re.fullmatch(many[1] + r"(\d+)", an)) and int(m[1]) >= int(many[2]):
                at = len(fixed) + int(m[1]) - int(many[2])
            else:
                self.err(f"'{name}' has no input '{an}' (it has {', '.join(params)})", n.line, code="C0032")
                return None
            if at in found:
                self.err(f"'{name}' gets the same input twice", n.line, code="C0032")
            found[at] = e
        least = len(fixed) + (0 if not many else 1 if fixed else 2)
        if len(found) < least or not many and len(found) > least or sorted(found) != list(range(len(found))):
            wants = f"{least}{' or more' if many else ''} input{'s' if least != 1 else ''}" if params else "no inputs"
            self.err(f"'{name}' needs {wants}{': ' if params else ''}{', '.join(params)}", n.line, code="C0032")
            return None
        return [found[i] for i in sorted(found)]

    def builtin_call(self, n, name):
        nodes = self.in_order(n, name)
        if nodes is None:
            return "0", "unk", None
        args = [self.expr(e) for e in nodes]
        rule = BUILTINS[name]
        if rule == "operator":
            op, total = OPERATORS[name], args[0]
            if op not in (">", ">=", "=", "<=", "<", "<>"):
                for a in args[1:]:
                    total = self.operate(op, total, a, n)
                return total
            for a, b in zip(args, args[1:]):                       # GT(a, b, c) is a > b AND b > c
                total = self.operate(op, a, b, n)
            py = {"=": "==", "<>": "!="}.get(op, op)
            return (total if len(args) == 2 else (f"({f' {py} '.join(a[0] for a in args)})", "bool", ("prim", "BOOL")))
        code = [a[0] for a in args]
        kinds, types = [a[1] for a in args], [bare(a[2]) for a in args]
        if name in ("SHL", "SHR", "ROL", "ROR"):
            mask = mask_of(types[0])
            if kinds[0] not in ("int", "unk") or kinds[1] not in ("int", "unk"):
                self.err(f"'{name}' needs a bit value and an integer", n.line, code="C0032")
            if mask is None and name in ("ROL", "ROR"):
                self.err(f"'{name}' needs a value of type BYTE, WORD, DWORD or LWORD, for example WORD#16#00FF", n.line, code="C0032")
            code += [str(mask)] if mask is not None else []
        code = f"_bf_{name}({', '.join(code)})"
        if rule == "promote1":
            kinds, types = kinds[1:], types[1:]
        if rule == "real":
            return code, "real", None
        if rule in ("int", "str", "time", "dt"):
            return code, rule, None
        k = "real" if "real" in kinds else kinds[0] if len(set(kinds)) == 1 else "time" if "time" in kinds else \
            "str" if "str" in kinds else "unk"
        same = types[0] if all(t == types[0] for t in types) else None
        if k in ("int", "real") and same is None:
            for i, t in enumerate(types):
                same = wider(same, t) if i else t
        if rule == "same" and args:
            k, same = kinds[0], types[0]
        return code, k, same

    def bcd_call(self, n, src, tgt, to):
        if len(n.args) != 1:
            self.err("Conversion function expects exactly one argument", n.line)
            return "0", "unk", None
        c, k, ty = self.expr(n.args[0][1])
        self.check_assign(("prim", "DINT"), k, ty, n.line)
        return f"_cv_{tgt}({'_to_bcd' if to else '_from_bcd'}({c}))", "int", ("prim", tgt)

    def conv_call(self, n, src, tgt):
        if len(n.args) != 1:
            self.err(f"Conversion function expects exactly one argument", n.line)
            return "0", "unk", ("prim", tgt)
        c, k, ty = self.expr(n.args[0][1])
        if src is None:
            src = {"time": "TIME", "bool": "BOOL", "real": "REAL", "str": "STRING",
                   "date": "DATE", "tod": "TOD", "dt": "DT"}.get(k, "DINT")
            if ty and ty[0] == "prim":
                src = ty[1]
        t = ("prim", tgt)
        return f"_conv({src!r}, {tgt!r}, {c})", tkind(t), t

    def user_func_call(self, n, f, callee=None):
        pos, back = f["params"], f["back"]
        args_pos, kws, i = [], [], 0
        before, writes, given = [], [], set()
        for (an, e, out) in n.args:
            if out:
                o = next((q for q in f["outs"] if q.name == an), None)
                if o is None:
                    self.err(f"'{an}' is not an output of '{f['text']}'", n.line, code="C0040")
                    continue
                pre, _, _, tty, write = self.place(e, f"{o.text} =>")
                self.check_assign(tty, tkind(o.type), o.type, n.line)
                before += pre
                writes.append(lambda t, o=o, tty=tty, write=write: write(self.coerce_back(f"{t}[{back.index(o) + 1}]", o.type, tty)))
                continue
            if an is None:
                if i >= len(pos):
                    self.err(f"Too many arguments for function '{f['text']}' (expects {len(pos)})", n.line, code="C0032")
                    continue
                p = pos[i]; i += 1
            else:
                p = next((q for q in pos if q.name == an), None)
                if p is None:
                    self.err(f"Function '{f['text']}' has no parameter '{an}'", n.line, code="C0032")
                    continue
            given.add(p.name)
            if p.kind == "inout":
                pre, c, k, ty, write = self.place(e, p.text)
                before += pre
                if p in back:
                    writes.append(lambda t, p=p, ty=ty, write=write: write(self.coerce_back(f"{t}[{back.index(p) + 1}]", p.type, ty)))
            else:
                c, k, ty = self.expr(e)
            c = self.argument(p.type, c, k, ty, n.line)
            if an is None:
                args_pos.append(c)
            else:
                kws.append(f"{p.py}={c}")
        for p in pos:
            if p.kind == "inout" and p.name not in given:
                self.err(f"'{f['text']}' needs {p.text} := in every call", n.line, code="C0040")
        rt = f["ret"]
        code = f"{callee or 'f_' + f['name']}({', '.join(args_pos + kws)})"
        if back:
            t = self.temp()
            steps = before + [f"{t} := {code}"] + [w(t) for w in writes] + [f"{t}[0]"]
            code = f"({', '.join(steps)})[-1]"
        elif before:
            code = f"({', '.join(before + [code])})[-1]"
        return code, tkind(rt), rt

    def coerce_back(self, code, ty, target):
        """Value of an output or VAR_IN_OUT of a call -> code to store it in a variable of type target"""
        return code if target is None or target[0] not in SMALL else self.coerce(code, tkind(ty), target)

    def argument(self, tty, code, k, ety, line):
        if tty[0] == "itf":
            return self.to_interface(tty, code, k, ety, line)
        if tty[0] == "fb" and ety is not None and k != "unk" and not (ety[0] == "fb" and self.extends(ety[1], tty[1])):
            self.err(f"Expected a variable of type {tty[1]}, not {tdisp(ety, k)}", line, code="C0032")
        self.check_assign(tty, k, ety, line)
        return code

    # ── statements ───────────────────────────────────────────────────────
    def stmt(self, s):
        self.cur = s.line
        getattr(self, "s_" + s.k)(s)

    def s_assign(self, s):
        prop = self.member_owner(s.target, "props")
        if prop:
            obj, p = prop
            if not p["set"]:
                self.err(f"Property '{p['text']}' has no SET, so it cannot be written", s.line, code="C0040")
            ec, ek, ety = self.expr(s.expr)
            value = self.argument(p["type"], ec, ek, ety, s.line)
            self.emit(f"{obj}.set_{p['name'].lower()}({self.coerce(value, ek, p['type'])})")
            return
        tc, tk, tty, base = self.designator(s.target)
        if tty is not None and tty[0] == "itf":
            ec, ek, ety = self.expr(s.expr)
            self.emit(f"{tc} = {self.to_interface(tty, ec, ek, ety, s.line)}")
            return
        if base is not None and base.const:
            self.err(f"Cannot write to constant '{base.text}'", s.line, code="C0032")
        if tty is not None and tty[0] == "fb":
            self.err("Cannot assign to a function block instance", s.line, code="C0032")
        self.no_input(base, s.line)
        ec, ek, ety = self.expr(s.expr)
        self.check_assign(tty, ek, ety, s.line)
        if tty is not None and tty[0] in ("array", "struct"):
            self.emit(f"{tc}.assign({ec})")
            return
        self.emit(f"{tc} = {self.coerce(ec, ek, tty)}")

    def s_if(self, s):
        for i, (cond, body) in enumerate(s.branches):
            cc, ck, cty = self.expr(cond)
            self.need_bool(ck, cty, cond.line)
            self.emit(("if " if i == 0 else "elif ") + f"{cc}:", cond.line)
            self.block(body)
        if s.else_ is not None:
            self.emit("else:")
            self.block(s.else_)

    def s_case(self, s):
        ec, ek, ety = self.expr(s.expr)
        if ek not in ("int", "unk"):
            self.err(f"CASE selector must be an integer or enumeration, not {tdisp(ety, ek)}", s.line)
        tv = f"_c{self.tmp}"; self.tmp += 1
        self.emit(f"{tv} = {ec}")
        first = True
        for sels, body in s.branches:
            conds = []
            for kind, a, b in sels:
                ac, ak, _ = self.expr(a)
                if kind == "val":
                    conds.append(f"{tv} == {ac}")
                else:
                    bc, bk, _ = self.expr(b)
                    conds.append(f"{ac} <= {tv} <= {bc}")
            self.emit(("if " if first else "elif ") + " or ".join(conds) + ":", sels[0][1].line)
            first = False
            self.block(body)
        if s.else_ is not None:
            if first:
                self.emit("if True:")
            else:
                self.emit("else:")
            self.block(s.else_)

    def s_for(self, s):
        vc, vk, vty, base = self.designator(s.var)
        if vk not in ("int", "unk"):
            self.err(f"FOR loop variable must be an integer, not {tdisp(vty, vk)}", s.line)
        if base is not None and base.const:
            self.err(f"Cannot use constant '{base.text}' as FOR variable", s.line)
        self.no_input(base, s.line)
        a, ak, _ = self.expr(s.start)
        b, bk, _ = self.expr(s.end)
        st = self.expr(s.step)[0] if s.step is not None else "1"
        for kk in (ak, bk):
            if kk not in ("int", "unk"):
                self.err("FOR loop bounds must be integers", s.line)
        n = self.tmp; self.tmp += 1
        self.emit(f"_q{n} = _range({a}, {b}, {st})")
        self.emit(f"for _i{n} in _q{n}:")
        with self.indent():
            self.emit("_wd()")
            self.emit(f"{vc} = _i{n}")
        self.block_nopass(s.body)
        self.emit("else:")                       # as in CODESYS, the variable is one step behind the end now
        with self.indent():
            self.emit(f"{vc} = {self.coerce(f'(_q{n}[-1] + _q{n}.step if _q{n} else _q{n}.start)', 'unk', vty)}")

    def block_nopass(self, body):
        with self.indent():
            for st in body:
                self.stmt(st)

    def s_while(self, s):
        cc, ck, cty = self.expr(s.cond)
        self.need_bool(ck, cty, s.line)
        self.emit(f"while {cc}:")
        with self.indent():
            self.emit("_wd()")
        self.block_nopass(s.body)

    def s_repeat(self, s):
        cc, ck, cty = self.expr(s.cond)
        self.need_bool(ck, cty, s.line)
        n = self.tmp; self.tmp += 1
        self.emit(f"_r{n} = True")
        self.emit(f"while _r{n} or not {cc}:")
        with self.indent():
            self.emit(f"_r{n} = False")
            self.emit("_wd()")
        self.block_nopass(s.body)

    def s_exit(self, s):
        self.emit("break")

    def s_continue(self, s):
        self.emit("continue")

    def s_return(self, s):
        self.emit(f"return {self.scope.result}".rstrip())

    def s_callstmt(self, s):
        c = s.callee
        if self.member_owner(c, "methods"):
            self.emit(self.call_expr(Node("call", s.line, callee=c, args=s.args))[0])
            return
        if c.k == "self":
            fb = self.designator(c)[2]
            if fb is None:
                return
            if c.base:                               # the code of the block that this one extends
                if s.args:
                    self.err("SUPER^() takes no inputs, because both blocks have the same variables", s.line, c.col, "C0032")
                self.emit(f"self._code_{fb[1]}()")
                return
            if self.scope.kind == "fb":
                self.err("A function block cannot call itself", s.line, c.col, "C0040")
                return
        if c.k == "member" and self.designator(c.obj)[2] is not None and self.designator(c.obj)[2][0] == "itf":
            itf = self.itfs[self.designator(c.obj)[2][1]]
            self.err(f"Interface '{itf['text']}' has no method '{c.text}'", s.line, c.col, "C0040")
            return
        if c.k == "var":
            name = c.name
            sym = self.lookup(name)
            if sym is None:
                if name in self.funcs:
                    code, _, _ = self.user_func_call(Node("call", s.line, callee=c, args=s.args), self.funcs[name])
                    self.emit(code); return
                if name in self.prog_names:
                    if s.args:
                        self.err("Programs have no parameters", s.line)
                    self.emit(f"_progs[{name!r}].call()"); return
                if name in BUILTINS or re.fullmatch(r"[A-Z0-9]*_?TO_[A-Z0-9]+", name):
                    code, _, _ = self.call_expr(Node("call", s.line, callee=c, args=s.args))
                    self.emit(code); return
                self.err(f"Unknown function block or function '{c.text}'", s.line, getattr(c, "col", 0), "C0018")
                return
        code, kind, ty, base = self.designator(c)
        if ty is None:
            return
        if ty[0] != "fb":
            self.err(f"'{getattr(c, 'text', 'expression')}' is not a function block and cannot be called", s.line, code="C0040")
            return
        self.fb_call(code, ty[1], s)

    def fb_call(self, code, fbname, s):
        sig = self.fb_sigs[fbname]
        inputs = [n for n, _ in sig["inputs"]]
        outs = [n for n, _ in sig["outputs"]]
        kws, post, pi = [], [], 0
        pins = sig.get("alias", {})
        s.args = [(pins.get(an, an), e, is_out) for an, e, is_out in s.args]
        given = {an for an, _, is_out in s.args if an and not is_out}
        given |= set(inputs[:sum(1 for an, _, is_out in s.args if an is None and not is_out)])
        for missing in sorted(sig.get("required", set()) - given):
            self.err(f"'{sig['text']}' needs {missing} := in every call", s.line, code="C0040")
        for (an, e, is_out) in s.args:
            if is_out:
                if an not in outs:
                    self.err(f"'{an}' is not an output of '{fbname}'", s.line, code="C0040")
                    continue
                tc, tk, tty, base = self.designator(e)
                if base is not None and base.const:
                    self.err(f"'{base.text}' cannot receive an output with '=>'", s.line, code="C0032")
                self.no_input(base, s.line)
                mty = sig["members"][an]
                self.check_assign(tty, tkind(mty), mty, s.line)
                if tty is not None and tty[0] in ("array", "struct"):
                    post.append(f"{tc}.assign({code}.{pyname(an)})")
                    continue
                post.append(f"{tc} = {self.coerce(f'{code}.{pyname(an)}', tkind(mty), tty)}")
                continue
            if an is None:
                if pi >= len(inputs):
                    self.err(f"Too many arguments for '{fbname}' (expects {len(inputs)})", s.line, code="C0032")
                    continue
                an = inputs[pi]; pi += 1
            elif an not in inputs:
                self.err(f"'{an}' is not an input of '{fbname}'", s.line, code="C0040")
                continue
            mty = sig["members"][an]
            if an in sig.get("inouts", ()):
                pre, ec, ek, ety, write = self.place(e, an)
                ec = self.argument(mty, ec, ek, ety, s.line)
                for p in pre:
                    self.emit(p)
                if mty[0] in SMALL:
                    kws.append(f"{pyname(an)}={self.coerce(ec, ek, mty)}")
                    post.append(write(self.coerce_back(f"{code}.{pyname(an)}", mty, ety)))
                else:
                    kws.append(f"{pyname(an)}={ec}")
                continue
            ec, ek, ety = self.expr(e)
            ec = self.argument(mty, ec, ek, ety, s.line)
            if mty[0] in ("array", "struct") and sig["kind"] != "STD":
                self.emit(f"{code}.{pyname(an)}.assign({ec})")
                continue
            kws.append(f"{pyname(an)}={self.coerce(ec, ek, mty)}")
        self.emit(f"{code}.call({', '.join(kws)})")
        for p in post:
            self.emit(p)

    # ── program organisation units ───────────────────────────────────────
    def build_sig(self, pou, syms):
        ins = [(s.name, s.type) for s in syms.values() if s.kind in ("input", "inout")]
        outs = [(s.name, s.type) for s in syms.values() if s.kind in ("output", "inout")]
        members = {s.name: s.type for s in syms.values()}
        public = {s.name for s in syms.values() if s.kind in ("input", "output", "inout")}
        required = {s.name for s in syms.values() if s.kind == "inout"}
        return dict(kind=pou.kind, text=pou.text, inputs=ins, outputs=outs, members=members, public=public,
                    required=required, inouts=required, syms=syms, base=None)

    @staticmethod
    def std_type(t):
        if t in PRIM_ALL:
            return ("prim", t)
        if t == "LREALS":
            return ("array", None, None, ("prim", "LREAL"))      # any length
        return ("fb", t) if t in STD_FBS else ("enum", t)

    def add_members(self, sig, members, taken=(), owner=None):
        """Resolve the methods and properties of an interface or function block into its signature."""
        sig["methods"], sig["props"] = {}, {}
        seen = set(taken)
        for m in members:
            if m.name in seen:
                self.err(f"Duplicate identifier '{m.text}'", m.line, code="C0021")
            seen.add(m.name)
            how = dict(access=m.access, owner=owner, abstract=m.abstract, final=m.final, override=m.override, line=m.line)
            if m.k == "property":
                m.rtype = self.resolve_type(m.type, m.line)
                sig["props"][m.name] = dict(name=m.name, text=m.text, type=m.rtype, get=m.get is not None,
                                            set=m.set is not None, **how)
                for part in filter(None, (m.get, m.set)):
                    part.syms = self.member_syms(part.decls, m, m.rtype)
            else:
                rt = self.resolve_type(m.ret, m.line) if m.ret else None
                m.syms = self.member_syms(m.decls, m, rt)
                sig["methods"][m.name] = dict(name=m.name, text=m.text, ret=rt, **self.pins(m.syms), **how)

    @staticmethod
    def pins(syms):
        """Parameters and outputs of a function or method; back: what a call returns behind the result."""
        params = [s for s in syms.values() if s.kind in ("input", "inout")]
        outs = [s for s in syms.values() if s.kind == "output"]
        return dict(params=params, outs=outs, back=outs + [s for s in params if s.kind == "inout" and s.type[0] in SMALL])

    def member_syms(self, decls, m, value_type):
        syms = self.make_syms(decls, "pou")
        for s in syms.values():
            if s.addr:
                self.err("Direct addresses (AT) are only allowed in programs and global variables", s.line)
        if value_type is not None:
            if m.name in syms:
                self.err(f"Duplicate identifier '{m.text}'", m.line, code="C0021")
            syms[m.name] = Sym(m.name, value_type, "ret", line=m.line, text=m.text)
        return syms

    # ── inheritance ──────────────────────────────────────────────────────
    def bases_first(self, nodes, bases_of, what):
        """The nodes in an order in which everything that is extended comes before what extends it."""
        names, done, out = {n.name: n for n in nodes}, set(), []

        def visit(n, path):
            if n.name in done:
                return
            for ref in list(bases_of(n)):
                if ref.u in path + [n.name]:
                    self.err(f"'{n.text}' extends itself", n.line, code="C0045")
                    bases_of(n).remove(ref)
                elif ref.u in names:
                    visit(names[ref.u], path + [n.name])
                else:
                    self.err(f"Cannot extend '{ref.text}': there is no {what} with this name" + (
                        " (a ready-made block cannot be extended; declare it as a variable instead)" if ref.u in STD_FBS else ""),
                        ref.line, ref.col, "C0040")
                    bases_of(n).remove(ref)
            done.add(n.name)
            out.append(n)
        for n in nodes:
            visit(n, [])
        return out

    @staticmethod
    def shape(m):
        """What a caller sees of a method or property"""
        if "type" in m:
            return bare(m["type"])
        return bare(m["ret"]), [(a.name, bare(a.type), a.kind) for a in m["params"] + m["outs"]]

    def inherit_interfaces(self, i, itf):
        itf["all"] = {i.name}
        for ref in i.bases:
            other = self.itfs[ref.u]
            itf["all"] |= other["all"]
            for table in ("methods", "props"):
                for name, m in other[table].items():
                    if name in itf["methods"] or name in itf["props"]:
                        if self.shape(itf[table].get(name, {"type": None})) != self.shape(m):
                            self.err(f"'{m['text']}' is in '{i.text}' and in '{ref.text}', but not the same", i.line, code="C0021")
                        continue
                    itf[table][name] = m

    def inherit(self, p, sig, own):
        """Add what the block p takes over from its base to its signature. own: the variables that p declares itself."""
        base = p.base and self.fb_sigs[p.base.u]
        for m in [*sig["methods"].values(), *sig["props"].values()]:
            if m["abstract"] and not p.abstract:
                self.err(f"'{p.text}' has the ABSTRACT member '{m['text']}', so it must be ABSTRACT as well", m["line"], code="C0040")
            if m["override"] and not (base and (m["name"] in base["methods"] or m["name"] in base["props"])):
                self.err(f"There is nothing to OVERRIDE for '{m['text']}'", m["line"], code="C0040")
        if not base:
            return
        if self.nodes[p.base.u].final:
            self.err(f"'{base['text']}' is FINAL and cannot be extended", p.base.line, p.base.col, "C0040")
        sig["base"] = p.base.u
        sig["implements"] += base["implements"]
        for table, other in (("methods", "props"), ("props", "methods")):
            for name, old in base[table].items():
                new = sig[table].get(name)
                if name in own or name in sig[other]:
                    self.err(f"'{old['text']}' already exists in '{base['text']}'", (own.get(name) or p).line, code="C0021")
                elif new is None:
                    sig[table][name] = old
                    if old["abstract"] and not p.abstract:
                        self.err(f"'{p.text}' must have its own '{old['text']}', because it is ABSTRACT in '{base['text']}'", p.line, code="C0040")
                elif old["final"] or old["access"] == "PRIVATE":
                    self.err(f"'{old['text']}' is {'FINAL' if old['final'] else 'PRIVATE'} in '{base['text']}' and cannot be replaced", new["line"], code="C0040")
                elif self.shape(new) != self.shape(old) or new["access"] != old["access"]:
                    self.err(f"'{old['text']}' differs from the one in '{base['text']}' (it needs the same inputs, types and access)", new["line"], code="C0040")
                elif table == "props":
                    new["get"], new["set"] = new["get"] or old["get"], new["set"] or old["set"]

    def check_implements(self, p, sig):
        names = [ref.u for ref in p.implements if ref.u in self.itfs]
        for ref in p.implements:
            if ref.u not in self.itfs:
                self.err(f"Unknown interface '{ref.text}'", ref.line, ref.col, "C0040")
        if sig["base"] in self.abstract:                 # what the base left open
            names += [n for n in sig["implements"] if n not in names]
        sig["implements"] = list(dict.fromkeys(x for n in sig["implements"] + names for x in self.itfs[n]["all"]))
        for itf in (self.itfs[n] for n in names if not p.abstract):
            for m in itf["methods"].values():
                own = sig["methods"].get(m["name"])
                if own is None:
                    self.err(f"'{p.text}' must implement method '{m['text']}' of '{itf['text']}'", p.line, code="C0040")
                elif self.shape(own) != self.shape(m) or own["access"] != "PUBLIC":
                    self.err(f"Method '{m['text']}' differs from interface '{itf['text']}' (it needs the same inputs, "
                             f"types and return type, and must be PUBLIC)", p.line, code="C0040")
            for m in itf["props"].values():
                own = sig["props"].get(m["name"])
                if own is None:
                    self.err(f"'{p.text}' must implement property '{m['text']}' of '{itf['text']}'", p.line, code="C0040")
                elif bare(own["type"]) != bare(m["type"]) or own["access"] != "PUBLIC":
                    self.err(f"Property '{m['text']}' needs type {tdisp(m['type'], '')} and PUBLIC access, as in "
                             f"interface '{itf['text']}'", p.line, code="C0040")
                else:
                    for part in ("get", "set"):
                        if m[part] and not own[part]:
                            self.err(f"Property '{m['text']}' needs a {part.upper()}, as in interface '{itf['text']}'",
                                     p.line, code="C0040")

    def compile(self):
        u = self.unit
        # enumerations; those of the motion library give way to the user's own
        for n, members in motion.ENUMS.items():
            self.enums[n] = {m.upper(): i for i, m in enumerate(members)} | {"__first__": 0}
            if n not in motion.QUALIFIED_ENUMS:
                self.enum_consts |= {m.upper(): (n, i) for i, m in enumerate(members)}
        for e in u["enums"]:
            if (e.name in self.enums and e.name not in motion.ENUMS) or e.name in PRIM_ALL or e.name in STD_FBS:
                self.err(f"Duplicate type name '{e.name}'", e.line, code="C0021")
                continue
            vals = {}
            for (m, v, ln) in e.members:
                if m in vals:
                    self.err(f"Duplicate enumerator '{m}'", ln, code="C0021")
                vals[m] = v
                if not e.qualified:              # {attribute 'qualified_only'}: only Type.Member is visible
                    # The same name in two enumerations is fine, but then it needs the type: Color#Red
                    other = self.enum_consts.get(m)
                    self.enum_consts[m] = (e.name, v) if other is None or other[0] in motion.ENUMS else (f"{other[0]}#{m} or {e.name}", None)
            vals["__first__"] = e.first
            self.enums[e.name] = vals
        for t in u["types"]:
            if t.name in self.types or t.name in PRIM_ALL or t.name in STD_FBS or \
                    t.name in self.enums and t.name not in motion.ENUMS:
                self.err(f"Duplicate type name '{t.text}'", t.line, code="C0021")
                continue
            self.enums.pop(t.name, None)
            self.types[t.name] = t
            if t.k == "struct":
                self.structs[t.name] = dict(text=t.text, fields={})
        # POU names
        seen = set(STD_FBS)
        for p in u["pous"]:
            if p.name in seen or p.name in self.types:
                self.err(f"Duplicate or reserved POU name '{p.text}'", p.line, code="C0021")
            seen.add(p.name)
            if p.kind == "FUNCTION_BLOCK":
                self.fb_names.add(p.name)
                self.nodes[p.name] = p
                if p.abstract:
                    self.abstract.add(p.name)
                p.bases = [p.base] if p.base else []
            elif p.kind == "PROGRAM":
                self.prog_names.append(p.name)
        for i in u["interfaces"]:
            if i.name in seen or i.name in self.enums or i.name in PRIM_ALL or i.name in self.itfs or \
                    i.name in self.types:
                self.err(f"Duplicate type name '{i.text}'", i.line, code="C0021")
            self.itfs[i.name] = dict(text=i.text)
        u["interfaces"] = self.bases_first(u["interfaces"], lambda i: i.bases, "INTERFACE")
        blocks = self.bases_first([p for p in u["pous"] if p.kind == "FUNCTION_BLOCK"], lambda p: p.bases, "FUNCTION_BLOCK")
        u["pous"] = blocks + [p for p in u["pous"] if p.kind != "FUNCTION_BLOCK"]
        for p in blocks:
            p.base = p.bases[0] if p.bases else None
            if p.base:
                self.is_base.add(p.base.u)
        # std FB signatures
        for n, sg in STD_FBS.items():
            ins = [(a.upper(), self.std_type(t)) for a, t in sg["inputs"]]
            outs = [(a.upper(), self.std_type(t)) for a, t in sg["outputs"]]
            self.fb_sigs[n] = dict(kind="STD", alias=PIN_ALIASES.get(n, {}), text=sg["text"], inputs=ins, outputs=outs,
                                   required={a.upper() for a, t in sg["inputs"] if t in motion.TYPES},
                                   members={a: t for a, t in ins + outs},
                                   public={a for a, _ in ins + outs})
        # symbol tables
        self.scope = Scope("global", "")
        self.resolve_structs()
        self.global_syms = self.make_syms(u["globals"], "global")
        for i in u["interfaces"]:
            self.add_members(self.itfs[i.name], i.members)
            self.inherit_interfaces(i, self.itfs[i.name])
        for p in u["pous"]:
            syms = self.make_syms(p.decls, "pou")
            if p.kind == "FUNCTION":
                rt = self.resolve_type(p.ret, p.line)
                syms[p.name] = Sym(p.name, rt, "ret", line=p.line, text=p.text)
                self.funcs[p.name] = dict(name=p.name, text=p.text, ret=rt, **self.pins(syms))
            else:
                own = syms
                if p.kind == "FUNCTION_BLOCK" and p.base:
                    inherited = self.nodes[p.base.u].syms
                    for s in own.values():
                        if s.name in inherited and not inherited[s.name].temp:      # a VAR_TEMP gives way to the new variable
                            self.err(f"'{s.text}' already exists in '{self.nodes[p.base.u].text}', which '{p.text}' extends", s.line, code="C0021")
                        elif s.name in self.fb_sigs[p.base.u]["methods"] or s.name in self.fb_sigs[p.base.u]["props"]:
                            pass                             # reported by inherit()
                    syms = inherited | own
                if p.name in self.is_base:                   # a block that extends this one may use the same name for its own
                    for s in own.values():
                        if s.temp:
                            s.py = f"{pyname(s.name)}__{p.name.lower()}"
                sig = self.fb_sigs[p.name] = self.build_sig(p, syms)
                sig["implements"] = []
                self.add_members(sig, p.members, syms, p.name)
                if p.kind == "FUNCTION_BLOCK":
                    self.inherit(p, sig, own)
                self.check_implements(p, sig)
                if sig["base"] and not p.body and self.nodes[sig["base"]].body:
                    self.warn(f"'{p.text}' has no code of its own, so a call of it does nothing. Write SUPER^(); to run the code of "
                              f"'{self.fb_sigs[sig['base']]['text']}'", p.line)
            p.syms = syms
        mains = [p for p in u["pous"] if p.kind == "PROGRAM"]
        if not mains:
            self.err("No PROGRAM found — add a PROGRAM PLC_PRG ... END_PROGRAM", 0, code="C0001")
        self.main = next((p.name for p in mains if p.name == "PLC_PRG"), mains[0].name if mains else None)

        # code generation
        self.gen_structs()
        self.gen_globals()
        for p in u["pous"]:
            self.cur = p.line
            if p.kind == "FUNCTION":
                self.gen_function(p)
            else:
                self.gen_class(p)
        self.cur = 0
        gtypes = {s.py: tstr(s.type) for s in self.global_syms.values()}
        gnames = {s.py: s.text for s in self.global_syms.values()}
        self.emit("_PROGS = " + repr([(n, f"PRG_{n}") for n in self.prog_names]))
        self.emit(f"_MAIN = {self.main!r}")
        self.emit("_IO = " + repr(self.io))
        self.emit("_ENUMS = " + repr({k: {v: n for n, v in d.items() if n != "__first__"} for k, d in self.enums.items()}))
        self.emit(f"_GTYPES = {gtypes!r}")
        self.emit(f"_GNAMES = {gnames!r}")
        if self.errors:
            raise STCompileError(sorted(set(self.errors), key=lambda e: (e[0], e[1])), self.src)
        code = "\n".join("    " * i + t for i, t, _ in self.lines) + "\n"
        line_map = {n + 1: ln for n, (_, _, ln) in enumerate(self.lines)}
        return dict(code=code, line_map=line_map, main=self.main, programs=self.prog_names,
                    pous=u["pous"], globals=self.global_syms, warnings=sorted(self.warnings))

    def resolve_structs(self):
        for name, st in self.structs.items():
            st["fields"].update(self.make_syms(self.types[name].fields, "pou"))
            for f in st["fields"].values():
                inner = f.type
                while inner[0] == "array":
                    inner = inner[3]
                if f.addr or inner[0] in ("fb", "itf"):
                    self.err(f"'{f.text}': a STRUCT holds values, no function blocks, interfaces or addresses", f.line, code="C0045")

        def inside(name, path):
            for f in self.structs[name]["fields"].values():
                t = f.type
                while t[0] == "array":
                    t = t[3]
                if t[0] == "struct" and t[1] in path:
                    self.err(f"STRUCT '{self.structs[name]['text']}' contains itself", f.line, code="C0045")
                    f.type = ("prim", "INT")
                elif t[0] == "struct":
                    inside(t[1], path + [t[1]])
        for name in self.structs:
            inside(name, [name])

    def gen_structs(self):
        self.scope = Scope("global", "")
        for name, st in self.structs.items():
            fields = st["fields"].values()
            self.emit(f"class ST_{name}(_Struct):")
            with self.indent():
                self.emit(f"_fields = {tuple(f.py for f in fields)!r}")
                self.emit(f"_types = {({f.py: tstr(f.type) for f in fields})!r}")
                self.emit(f"_names = {({f.py: f.text for f in fields})!r}")
                self.emit("def __init__(self, _rt):")
                with self.indent():
                    self.emit("pass")
                    for f in fields:
                        self.cur = f.line
                        self.emit(f"self.{f.py} = {self.init_code(f)}")

    def gen_globals(self):
        self.scope = Scope("global", "")
        self.emit("def _init_globals(_G, _rt):")
        with self.indent():
            self.emit("pass")
            for s in self.global_syms.values():
                self.cur = s.line
                self.emit(f"_G.{s.py} = {self.init_code(s)}")
                if s.addr:
                    self.io.append((s.addr, "G", s.py, tstr(s.type)))
            for owner, syms in self.callables():         # VAR_STAT of functions and methods keeps its value
                for s in syms.values():
                    if s.static:
                        self.cur, s.py = s.line, f"_stat_{owner}_{s.name}"
                        self.emit(f"_G.{s.py} = {self.init_code(s)}")

    def callables(self):
        """-> (unique name, symbols) of every function, method and property accessor"""
        for p in self.unit["pous"]:
            if p.kind == "FUNCTION":
                yield p.name, p.syms
            for m in p.members:
                for what, part in [("m", m)] if m.k == "method" else [("get", m.get), ("set", m.set)]:
                    if part:
                        yield f"{p.name}_{what}_{m.name}", part.syms

    def gen_class(self, p):
        syms = p.syms
        is_fb = p.kind == "FUNCTION_BLOCK"
        self.scope = Scope("fb" if is_fb else "prog", p.name, syms, fb=p.name if is_fb else None)
        cls = ("PRG_" if p.kind == "PROGRAM" else "FB_") + p.name
        sig = self.fb_sigs[p.name]
        self.emit(f"class {cls}({'FB_' + sig['base'] if sig['base'] else '_FB'}):")
        with self.indent():
            if sig["base"] or p.name in self.is_base:
                self.emit(f"_alias = {({pyname(s.name): s.py for s in syms.values() if s.py != pyname(s.name)})!r}")
            self.emit(f"_inputs = {tuple(pyname(n) for n, _ in sig['inputs'])!r}")
            self.emit(f"_outputs = {tuple(pyname(n) for n, _ in sig['outputs'])!r}")
            self.emit(f"_types = {({s.py: tstr(s.type) for s in syms.values()})!r}")
            self.emit(f"_names = {({s.py: s.text for s in syms.values()})!r}")
            self.emit(f"_kinds = {({s.py: s.kind for s in syms.values()})!r}")
            self.emit("def __init__(self, _rt):")
            with self.indent():
                self.emit("self._rt = _rt")
                base = sig["base"]
                while base:                                  # some are not in syms, because this block has its own of that name
                    for s in self.nodes[base].syms.values():
                        if s.temp:
                            self.emit(f"self.{s.py} = {self.init_code(s)}", s.line)
                    base = self.fb_sigs[base]["base"]
                for s in syms.values():
                    self.cur = s.line
                    if s.addr and p.kind != "PROGRAM":
                        self.err("Direct addresses (AT) are only allowed in programs and global variables", s.line)
                    self.emit(f"self.{s.py} = {self.init_code(s)}")
                    if s.addr and p.kind == "PROGRAM":
                        self.io.append((s.addr, p.name, s.py, tstr(s.type)))
                    if s.edge:
                        self.emit(f"self._last_{s.py} = False")
            self.gen_body(p, syms)
            for m in p.members:
                if m.abstract:
                    continue
                if m.k == "method":
                    self.gen_callable(m, f"m_{m.name.lower()}", m.name if m.ret else None, p)
                    continue
                if m.get:
                    m.get.name = m.name
                    self.gen_callable(m.get, f"get_{m.name.lower()}", m.name, p)
                if m.set:
                    m.set.syms[m.name].kind = "input"
                    self.gen_callable(m.set, f"set_{m.name.lower()}", None, p)

    @staticmethod
    def enable(syms):
        """The pins EN and ENO, if the block was declared with both of them."""
        en, eno = syms.get("EN"), syms.get("ENO")
        if en and eno and en.kind == "input" and eno.kind == "output" and tkind(en.type) == tkind(eno.type) == "bool":
            return en, eno
        return None

    def gen_body(self, p, syms):
        """_body runs in every call. What belongs to the declaration comes first, then the code of the user."""
        en, edges = self.enable(syms), [s for s in syms.values() if s.edge]
        is_base = p.name in self.is_base             # then SUPER^() must be able to run the code alone

        def start_temps():
            for s in syms.values():
                if s.temp:
                    self.cur = s.line
                    self.emit(f"self.{s.py} = {self.init_code(s)}")
            self.cur = p.line
        self.cur = p.line
        self.emit("def _body(self):")
        with self.indent():
            if not is_base:
                start_temps()
            if en:
                self.emit(f"self.{en[1].py} = self.{en[0].py}")
                self.emit(f"if not self.{en[0].py}: return")
            for i, s in enumerate(edges):
                level = f"_e{i}" if s.edge == "R_EDGE" else f"(not _e{i})"
                self.emit(f"_e{i} = self.{s.py}")
                self.emit(f"self.{s.py}, self._last_{s.py} = {level} and not self._last_{s.py}, {level}")
            if edges or is_base:
                self.emit(f"self._code_{p.name}()")
                for i, s in enumerate(edges):
                    self.emit(f"self.{s.py} = _e{i}")
        if edges or is_base:
            self.emit(f"def _code_{p.name}(self):")
        if is_base:
            with self.indent():
                start_temps()
        self.block(p.body)

    def gen_function(self, p):
        self.gen_callable(p, f"f_{p.name}", p.name)

    def gen_callable(self, p, pyname_, ret_name, fb=None):
        """A FUNCTION, or a method or property accessor of fb. ret_name: variable that holds the result."""
        syms = p.syms
        self.cur = p.line
        self.scope = Scope("func", ret_name, syms, fb=fb.name if fb else None, outer=fb.syms if fb else None)
        self.scope.owner = f"{fb.name}.{pyname_}" if fb else p.name
        self.scope.setter = pyname_[4:].upper() if fb and pyname_.startswith("set_") else None
        ret = syms[ret_name] if ret_name else None
        pins = self.pins(syms)
        result = self.coerce(ret.py, tkind(ret.type), ret.type) if ret else ""
        if pins["back"]:
            result = f"({', '.join([result or 'None'] + [self.coerce(s.py, tkind(s.type), s.type) for s in pins['back']])})"
        self.scope.result = result
        dflt = [f"{s.py}={self.init_code(s) if s.type[0] in SMALL else 'None'}" for s in pins["params"]]
        self.emit(f"def {pyname_}({', '.join((['self'] if fb else []) + dflt)}):")
        with self.indent():
            for s in pins["params"]:
                if s.type[0] in ("prim", "enum"):
                    self.emit(f"{s.py} = {self.coerce(s.py, 'unk', s.type)}")
                elif s.type[0] in ("array", "struct") and s.kind == "input":       # the caller keeps its own values
                    self.emit(f"{s.py} = {self.default_code(s.type)} if {s.py} is None else {s.py}.copy()")
            if ret:
                self.emit(f"{ret.py} = {self.default_code(ret.type)}")
            for s in syms.values():
                if s.kind in ("local", "output") and s is not ret and not s.static:
                    self.cur = s.line
                    self.emit(f"{s.py} = {self.init_code(s)}")
            self.cur = p.line
            en = self.enable(syms)
            if en:
                self.emit(f"{en[1].py} = {en[0].py}")
                self.emit(f"if not {en[0].py}: return {result}")
        self.block_nopass(p.body)
        with self.indent():
            self.emit(f"return {result}".rstrip())


def compile_st(src):
    """Source text -> dict(code, line_map, main, ...)   (raises STCompileError)."""
    try:
        unit = parse_st(src)
    except STError as e:
        raise STCompileError([(e.line, e.col, e.code, e.msg)], src) from None
    return Compiler(unit, src).compile()


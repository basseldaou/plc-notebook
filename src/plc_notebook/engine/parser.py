"""Lexer and parser for IEC 61131-3 Structured Text (CODESYS dialect)."""
import datetime
import re

# ════════════════════════════════════════════════════════════════════════════
#  Errors
# ════════════════════════════════════════════════════════════════════════════
class STError(Exception):
    """Lexical / syntax error with a source position."""
    def __init__(self, msg, line=0, col=0, code="C0032"):
        super().__init__(msg)
        self.msg, self.line, self.col, self.code = msg, line, col, code


class STCompileError(Exception):
    """One or more compile errors, formatted in the style of the CODESYS message window."""
    def __init__(self, errors, src):
        self.errors, self.src = errors, src          # errors: [(line, col, code, msg)]
        super().__init__(self.render())

    def render(self):
        lines = self.src.splitlines()
        out = []
        for (ln, col, code, msg) in self.errors:
            text = lines[ln - 1] if 0 < ln <= len(lines) else ""
            out.append(f"  Error {code}: line {ln}" + (f", col {col}" if col else "") + f": {msg}")
            if text:
                out.append(f"      {ln:>4} | {text}")
                if col:
                    out.append("           | " + " " * (col - 1) + "^")
        n = len(self.errors)
        return f"Build FAILED — {n} error{'s' if n != 1 else ''}\n" + "\n".join(out)


# ════════════════════════════════════════════════════════════════════════════
#  Lexer
# ════════════════════════════════════════════════════════════════════════════
_TIME_UNITS = {"d": 86_400_000, "h": 3_600_000, "m": 60_000, "s": 1000,
               "ms": 1, "us": 0.001, "ns": 0.000001}

_TOKEN_RE = re.compile(r"""
   (?P<ws>[ \t\r\n]+)
 | (?P<cmt>\(\*.*?\*\))
 | (?P<lcmt>//[^\n]*)
 | (?P<pragma>\{[^}]*\})
 | (?P<time>(?:LTIME|TIME|LT|T)\#-?(?:\d+(?:\.\d+)?(?:ms|us|ns|d|h|m|s)_?)+)
 | (?P<date>(?:DATE_AND_TIME|DT|DATE|D)\#\d+-\d+-\d+(?:-\d+:\d+(?::\d+(?:\.\d+)?)?)?)
 | (?P<tod>(?:TIME_OF_DAY|TOD)\#\d+:\d+(?::\d+(?:\.\d+)?)?)
 | (?P<addr>%[IQM][XBWDL]?\d+(?:\.\d+)?)
 | (?P<based>(?:2|8|16)\#[0-9A-Fa-f_]+)
 | (?P<real>\d[\d_]*\.\d[\d_]*(?:[eE][+-]?\d+)?|\d[\d_]*[eE][+-]?\d+)
 | (?P<int>\d[\d_]*)
 | (?P<str>'(?:\$.|''|[^'$\n])*'|"(?:\$.|""|[^"$\n])*")
 | (?P<id>[A-Za-z_][A-Za-z0-9_]*)
 | (?P<op>:=|=>|<>|<=|>=|\*\*|\.\.|[-+*/=<>(),;:.\[\]&\#^])
""", re.X | re.S | re.I)

_ESC = {"N": "\n", "n": "\n", "R": "\r", "r": "\r", "T": "\t", "t": "\t",
        "L": "\n", "l": "\n", "P": "\f", "p": "\f", "$": "$", "'": "'"}


class Tok:
    __slots__ = ("kind", "text", "u", "line", "col", "val", "pos", "pragmas")

    def __init__(self, kind, text, line, col, val=None):
        self.kind, self.text, self.line, self.col, self.val = kind, text, line, col, val
        self.u = text.upper()
        self.pos, self.pragmas = 0, ()       # offset in the source; {attribute ...} before this token

    def __repr__(self):
        return f"Tok({self.kind},{self.text!r},{self.line}:{self.col})"


def parse_time_literal(text):
    body = text.split("#", 1)[1]
    sign = -1 if body.startswith("-") else 1
    total = 0.0
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|us|ns|d|h|m|s)", body, re.I):
        total += float(num) * _TIME_UNITS[unit.lower()]
    return sign * int(round(total))


def unescape(literal):
    """The characters of a string literal, 'STRING' or "WSTRING". $41 (in a WSTRING $0041) is the character with that
    hexadecimal code; the quotation mark itself is written with a $ or twice."""
    quote, digits = literal[0], 4 if literal[0] == '"' else 2
    return re.sub(rf"\$([0-9A-Fa-f]{{{digits}}}|.)|{quote}{quote}",
                  lambda m: quote if m[1] is None else chr(int(m[1], 16)) if len(m[1]) == digits else _ESC.get(m[1], m[1]),
                  literal[1:-1])


def parse_date_literal(text):
    """D#2026-03-01, DT#2026-03-01-12:30:00 -> milliseconds since 1970-01-01; TOD#12:30:00 -> since midnight."""
    body = text.split("#", 1)[1]
    date, clock = [1970, 1, 1], body
    if "-" in body:
        date, clock = body.split("-", 3)[:3], "".join(body.split("-", 3)[3:])
    h, m, sec = ([float(x) for x in clock.split(":")] + [0.0, 0.0])[:3] if clock else (0, 0, 0)
    if h > 23 or m > 59 or sec >= 60:
        raise ValueError("The time of day goes from 00:00:00 to 23:59:59.999")
    days = (datetime.date(*map(int, date)) - datetime.date(1970, 1, 1)).days
    if days < 0:
        raise ValueError("Dates start at 1970-01-01")
    return days * 86_400_000 + int(h) * 3_600_000 + int(m) * 60_000 + round(sec * 1000)


def lex(src):
    toks, pos, line, ls = [], 0, 1, 0
    n = len(src)
    pragmas = []                             # (text, offset, line, col) waiting for the next token
    while pos < n:
        m = _TOKEN_RE.match(src, pos)
        col = pos - ls + 1
        if not m or (m.lastgroup == "op" and m.group() == "(" and src.startswith("(*", pos)):
            if src.startswith("(*", pos):
                raise STError("Unterminated comment '(*'", line, col)
            raise STError(f"Unexpected character {src[pos]!r}", line, col)
        kind, text = m.lastgroup, m.group()
        count = len(toks)
        if kind in ("ws", "cmt", "lcmt", "pragma"):
            if kind == "pragma":
                pragmas.append((text, pos, line, col))
            nl = text.count("\n")
            if nl:
                line += nl
                ls = pos + text.rfind("\n") + 1
        elif kind == "time":
            toks.append(Tok("time", text, line, col, parse_time_literal(text)))
        elif kind in ("date", "tod"):
            name = text.split("#")[0].upper()
            is_dt = name in ("DT", "DATE_AND_TIME")
            if kind == "date" and is_dt != (":" in text):
                raise STError(f"Write a {'date and time as DT#2026-03-01-12:30:00' if is_dt else 'date as D#2026-03-01'}", line, col)
            try:
                value = parse_date_literal(text)
            except ValueError as e:
                raise STError(f"'{text}' is not possible: {e}", line, col) from None
            toks.append(Tok("date", text, line, col, ("TOD" if kind == "tod" else "DT" if is_dt else "DATE", value)))
        elif kind == "based":
            b, digits = text.split("#")
            toks.append(Tok("int", text, line, col, int(digits.replace("_", ""), int(b))))
        elif kind == "int":
            toks.append(Tok("int", text, line, col, int(text.replace("_", ""))))
        elif kind == "real":
            toks.append(Tok("real", text, line, col, float(text.replace("_", ""))))
        elif kind == "str":
            toks.append(Tok("str", text, line, col, unescape(text)))
        elif kind == "addr":
            toks.append(Tok("addr", text, line, col, text.upper()))
        else:
            toks.append(Tok(kind, text, line, col))
        if len(toks) > count:
            toks[-1].pos = pos
            if pragmas:
                toks[-1].pragmas, pragmas = tuple(pragmas), []
        pos = m.end()
    toks.append(Tok("eof", "<end of file>", line, pos - ls + 1))
    toks[-1].pos = pos
    return toks


# ════════════════════════════════════════════════════════════════════════════
#  AST  (one generic node class keeps the parser compact)
# ════════════════════════════════════════════════════════════════════════════
class Node:
    def __init__(self, k, line, **kw):
        self.k, self.line = k, line
        self.__dict__.update(kw)

    def __repr__(self):
        d = {k: v for k, v in self.__dict__.items() if k not in ("k", "line")}
        return f"{self.k}({d})"


RESERVED = set("""IF THEN ELSIF ELSE END_IF CASE OF END_CASE FOR TO BY DO END_FOR WHILE END_WHILE
REPEAT UNTIL END_REPEAT EXIT CONTINUE RETURN VAR VAR_INPUT VAR_OUTPUT VAR_IN_OUT VAR_TEMP VAR_GLOBAL
VAR_STAT VAR_EXTERNAL END_VAR PROGRAM END_PROGRAM FUNCTION END_FUNCTION FUNCTION_BLOCK END_FUNCTION_BLOCK TYPE
END_TYPE AND OR XOR NOT MOD ARRAY AT STRUCT END_STRUCT
INTERFACE END_INTERFACE IMPLEMENTS EXTENDS METHOD END_METHOD PROPERTY END_PROPERTY END_GET END_SET THIS SUPER""".split())

ACCESS = ("PUBLIC", "PRIVATE", "PROTECTED", "INTERNAL")
MODIFIERS = ACCESS + ("ABSTRACT", "FINAL", "OVERRIDE")          # these are also allowed as names

VAR_SECTIONS = {"VAR": "local", "VAR_INPUT": "input", "VAR_OUTPUT": "output", "VAR_IN_OUT": "inout",
                "VAR_TEMP": "local", "VAR_GLOBAL": "global", "VAR_STAT": "local", "VAR_EXTERNAL": "external"}

TYPE_NAMES = {"TIME_OF_DAY": "TOD", "DATE_AND_TIME": "DT", "WSTRING": "STRING"}      # long name -> name used from here on


# ════════════════════════════════════════════════════════════════════════════
#  Parser  (recursive descent, IEC 61131-3 operator precedence)
# ════════════════════════════════════════════════════════════════════════════
class Parser:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    # ── token helpers ────────────────────────────────────────────────────
    def peek(self, k=0):
        return self.t[min(self.i + k, len(self.t) - 1)]

    def next(self):
        t = self.t[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def err(self, msg, tok=None):
        tok = tok or self.peek()
        raise STError(msg, tok.line, tok.col)

    def is_kw(self, *names):
        t = self.peek()
        return t.kind == "id" and t.u in names

    def is_op(self, *ops):
        t = self.peek()
        return t.kind == "op" and t.text in ops

    def accept_op(self, op):
        if self.is_op(op):
            return self.next()
        return None

    def accept_kw(self, kw):
        if self.is_kw(kw):
            return self.next()
        return None

    def expect_op(self, op):
        if not self.is_op(op):
            self.err(f"Expected '{op}' but found '{self.peek().text}'")
        return self.next()

    def expect_kw(self, kw):
        if not self.is_kw(kw):
            self.err(f"Expected '{kw}' but found '{self.peek().text}'")
        return self.next()

    def ident(self):
        t = self.peek()
        if t.kind != "id" or t.u in RESERVED:
            self.err(f"Expected an identifier but found '{t.text}'")
        return self.next()

    # ── compilation unit ─────────────────────────────────────────────────
    def parse(self):
        unit = {"pous": [], "globals": [], "enums": [], "interfaces": [], "types": []}
        while self.peek().kind != "eof":
            t = self.peek()
            if t.kind == "id" and t.u == "TYPE":
                self.parse_type_block(unit)
            elif t.kind == "id" and t.u == "VAR_GLOBAL":
                unit["globals"] += self.parse_var_block()
            elif t.kind == "id" and t.u in ("PROGRAM", "FUNCTION_BLOCK", "FUNCTION"):
                unit["pous"].append(self.parse_pou())
            elif t.kind == "id" and t.u == "INTERFACE":
                unit["interfaces"].append(self.parse_interface())
            else:
                self.err(f"Expected PROGRAM, FUNCTION_BLOCK, FUNCTION, INTERFACE, TYPE or VAR_GLOBAL but found '{t.text}'")
        return unit

    def parse_type_block(self, unit):
        outer = self.expect_kw("TYPE").pragmas
        while not self.is_kw("END_TYPE"):
            name = self.ident()
            qualified = any("qualified_only" in p[0].lower() for p in tuple(outer) + tuple(name.pragmas))
            self.expect_op(":")
            if self.is_kw("STRUCT"):
                self.next()
                fields = []
                while not self.is_kw("END_STRUCT"):
                    if self.peek().kind == "eof":
                        self.err("Missing END_STRUCT")
                    fields += self.parse_decl(dict(section="field", const=False, retain=False, static=False, temp=False))
                self.next()
                self.accept_op(";")
                if not fields:
                    self.err(f"STRUCT '{name.text}' has no elements", name)
                unit["types"].append(Node("struct", name.line, name=name.u, text=name.text, fields=fields))
                continue
            if self.peek().kind == "id" and self.peek(1).text == "(" and self.peek(2).kind == "id":
                self.next()                          # Color : INT (Red, Green); is the same as Color : (Red, Green) INT;
            if not self.is_op("("):                  # another name for a type: Percent : INT (0..100);
                ty = self.parse_type()
                init = self.parse_init() if self.accept_op(":=") else None
                self.expect_op(";")
                unit["types"].append(Node("alias", name.line, name=name.u, text=name.text, type=ty, init=init))
                continue
            self.expect_op("(")
            members, nxt = [], 0
            while True:
                m = self.ident()
                if self.accept_op(":="):
                    neg = bool(self.accept_op("-"))
                    t = self.next()
                    if t.kind != "int":
                        self.err("Enum values must be integer literals", t)
                    nxt = -t.val if neg else t.val
                members.append((m.u, nxt, m.line))
                nxt += 1
                if not self.accept_op(","):
                    break
            self.expect_op(")")
            if self.accept_op(":") or self.peek().kind == "id":      # optional base type (ignored)
                self.ident()
            first = members[0][1]
            if self.accept_op(":="):                                  # start value
                if self.peek(1).text in ("#", "."):
                    self.next(); self.next()
                m = self.ident()
                first = next((v for n, v, _ in members if n == m.u), None)
                if first is None:
                    self.err(f"'{m.text}' is not a member of '{name.text}'", m)
            self.expect_op(";")
            unit["enums"].append(Node("enum", name.line, name=name.u, members=members,
                                       qualified=qualified, first=first))
        self.expect_kw("END_TYPE")

    # ── declarations ─────────────────────────────────────────────────────
    def parse_var_block(self):
        hdr = self.next()
        section = VAR_SECTIONS[hdr.u]
        const = retain = False
        while self.is_kw("CONSTANT", "RETAIN", "PERSISTENT", "NON_RETAIN"):
            m = self.next().u
            const |= m == "CONSTANT"
            retain |= m in ("RETAIN", "PERSISTENT")
        decls = []
        while not self.is_kw("END_VAR"):
            if self.peek().kind == "eof":
                self.err("Missing END_VAR")
            decls += self.parse_decl(dict(section=section, const=const, retain=retain, static=hdr.u == "VAR_STAT",
                                          temp=hdr.u == "VAR_TEMP"))
        self.expect_kw("END_VAR")
        return decls

    def parse_decl(self, kind):
        """a, b AT %IX0.0 : BOOL := TRUE;   -> one node for each name"""
        names = [self.ident()]
        while self.accept_op(","):
            names.append(self.ident())
        addr = None
        if self.accept_kw("AT"):
            t = self.next()
            if t.kind != "addr":
                self.err("Expected a direct address such as %IX0.0 after AT", t)
            addr = t.val
        self.expect_op(":")
        ty = self.parse_type()
        edge = None
        if self.is_kw("R_EDGE", "F_EDGE"):
            edge = self.next()
            if ty != ("named", "BOOL") or kind["section"] != "input":
                self.err(f"{edge.text} is for inputs of type BOOL", edge)
            edge = edge.u
        init = None
        if self.accept_op(":="):
            init = self.parse_init()
        self.expect_op(";")
        return [Node("var", nm.line, name=nm.u, text=nm.text, type=ty, init=init, addr=addr, edge=edge, **kind)
                for nm in names]

    def parse_type(self):
        t = self.peek()
        if t.kind != "id":
            self.err(f"Expected a data type but found '{t.text}'")
        if t.u == "ARRAY":
            self.next()
            self.expect_op("[")
            dims = []
            while True:
                lo = self.const_int()
                self.expect_op("..")
                dims.append((lo, self.const_int()))
                if not self.accept_op(","):
                    break
            self.expect_op("]")
            self.expect_kw("OF")
            ty = self.parse_type()
            for lo, hi in reversed(dims):                # ARRAY[1..2, 1..3] is an array of arrays
                ty = ("array", lo, hi, ty)
            return ty
        if t.u in ("STRING", "WSTRING"):
            self.next()
            if self.is_op("[", "("):
                end = "]" if self.next().text == "[" else ")"
                size = self.peek()
                n = self.const_int()
                if n < 1:
                    self.err("The length of a STRING is at least 1", size)
                self.expect_op(end)
                return ("named", "STRING", n)
            return ("named", "STRING")
        if t.u in ("POINTER", "REF_TO", "STRUCT"):
            self.err(f"'{t.text}' is not supported by this virtual PLC")
        self.next()
        name = TYPE_NAMES.get(t.u, t.u)
        if self.is_op("(") and self.peek(1).kind in ("int", "op"):       # subrange: INT (0..100)
            self.next()
            lo = self.const_int()
            self.expect_op("..")
            hi = self.const_int()
            self.expect_op(")")
            return ("named", name, lo, hi)
        return ("named", name)

    def const_int(self):
        neg = bool(self.accept_op("-"))
        t = self.next()
        if t.kind != "int":
            self.err("Expected an integer constant", t)
        return -t.val if neg else t.val

    def parse_init(self):
        if self.is_op("["):
            line = self.next().line
            items = []
            while True:
                e = self.parse_init()
                if self.is_op("(") and e.k == "num":          # n(value) repeat form
                    self.next()
                    v = self.parse_init()
                    self.expect_op(")")
                    items += [v] * e.val
                else:
                    items.append(e)
                if not self.accept_op(","):
                    break
            self.expect_op("]")
            return Node("arrinit", line, items=items)
        if self.is_op("(") and self.peek(1).kind == "id" and self.peek(2).text == ":=":      # (x := 1, y := 2)
            line, fields = self.next().line, []
            while True:
                name = self.ident()
                self.expect_op(":=")
                fields.append((name, self.parse_init()))
                if not self.accept_op(","):
                    break
            self.expect_op(")")
            return Node("structinit", line, fields=fields)
        return self.parse_expr()

    # ── program organisation units ───────────────────────────────────────
    def parse_pou(self):
        kw = self.next()
        kind = kw.u
        words = self.modifiers(ACCESS + (("ABSTRACT", "FINAL") if kind == "FUNCTION_BLOCK" else ()))
        name = self.ident()
        ret = base = None
        if kind == "FUNCTION":
            self.expect_op(":")
            ret = self.parse_type()
        implements = []
        if self.is_kw("EXTENDS"):
            if kind != "FUNCTION_BLOCK":
                self.err("Only a FUNCTION_BLOCK or an INTERFACE can extend another one")
            self.next()
            base = self.ident()
            if self.is_op(","):
                self.err("A FUNCTION_BLOCK can extend only one other block. It can implement several interfaces")
        if self.is_kw("IMPLEMENTS"):
            if kind != "FUNCTION_BLOCK":
                self.err("Only a FUNCTION_BLOCK can implement an interface")
            self.next()
            implements.append(self.ident())
            while self.accept_op(","):
                implements.append(self.ident())
        decls = self.parse_locals()
        end = "END_" + kind
        # Methods and properties may stand before the code (IEC 61131-3) or after it (CODESYS export).
        members = self.parse_members(kind)
        body = self.parse_statements(lambda: self.is_kw(end, "METHOD", "PROPERTY"))
        members += self.parse_members(kind)
        self.expect_kw(end)
        return Node("pou", kw.line, kind=kind, name=name.u, text=name.text, ret=ret,
                    decls=decls, body=body, members=members, implements=implements, base=base,
                    abstract="ABSTRACT" in words, final="FINAL" in words)

    def modifiers(self, allowed):
        """PUBLIC, ABSTRACT, ... in front of a name, in any order"""
        words = []
        while self.is_kw(*allowed) and self.peek(1).kind == "id" and self.peek(1).u not in RESERVED:
            t = self.next()
            if t.u in words or t.u in ACCESS and any(w in ACCESS for w in words) or {t.u, *words} >= {"ABSTRACT", "FINAL"}:
                self.err(f"'{t.text}' does not fit to {' '.join(words)}", t)
            words.append(t.u)
        return words

    def parse_locals(self):
        decls = []
        while self.is_kw(*[k for k in VAR_SECTIONS if k != "VAR_GLOBAL"]):
            decls += self.parse_var_block()
        return decls

    # ── interfaces, methods, properties ──────────────────────────────────
    def parse_interface(self):
        line = self.next().line
        name = self.ident()
        bases = []
        if self.accept_kw("EXTENDS"):
            bases.append(self.ident())
            while self.accept_op(","):
                bases.append(self.ident())
        members = self.parse_members("INTERFACE")
        if not self.is_kw("END_INTERFACE"):
            self.err(f"Expected METHOD, PROPERTY or END_INTERFACE but found '{self.peek().text}'")
        self.next()
        return Node("interface", line, name=name.u, text=name.text, members=members, bases=bases)

    def parse_members(self, owner):
        out = []
        while self.is_kw("METHOD", "PROPERTY"):
            if owner not in ("FUNCTION_BLOCK", "INTERFACE"):
                self.err(f"A {owner} cannot have a {self.peek().u}. Use a FUNCTION_BLOCK")
            is_method = self.next().u == "METHOD"
            tok = self.peek()
            words = self.modifiers(MODIFIERS)
            access = next((w for w in words if w in ACCESS), "PUBLIC")
            if owner == "INTERFACE" and set(words) - {"PUBLIC"}:
                self.err("Interface members are always PUBLIC", tok)
            m = (self.parse_method if is_method else self.parse_property)(
                access, "INTERFACE" if owner == "INTERFACE" else "ABSTRACT" if "ABSTRACT" in words else None)
            m.abstract, m.final, m.override = "ABSTRACT" in words, "FINAL" in words, "OVERRIDE" in words
            out.append(m)
        return out

    def parse_method(self, access, signature):
        name = self.ident()
        ret = self.parse_type() if self.accept_op(":") else None
        decls = self.parse_locals()
        body = self.parse_statements(lambda: self.is_kw("END_METHOD") or signature)
        if signature and not self.is_kw("END_METHOD"):
            self.err("A METHOD in an INTERFACE has no code. Write the code in the FUNCTION_BLOCK" if signature != "ABSTRACT" else
                     "An ABSTRACT method has no code. Write the code in the blocks that extend this one")
        self.expect_kw("END_METHOD")
        return Node("method", name.line, name=name.u, text=name.text, access=access, ret=ret, decls=decls, body=body)

    def parse_property(self, access, signature):
        name = self.ident()
        self.expect_op(":")
        node = Node("property", name.line, name=name.u, text=name.text, access=access, type=self.parse_type(),
                    get=None, set=None)
        while self.is_kw("GET", "SET"):
            tok = self.next()
            part, end = tok.u.lower(), "END_" + tok.u
            if getattr(node, part) is not None:
                self.err(f"Second {tok.u} in property '{name.text}'", tok)
            decls = self.parse_locals()
            body = self.parse_statements(lambda: self.is_kw(end) or signature)
            if signature and not self.is_kw(end):
                self.err("A PROPERTY in an INTERFACE has no code. Write the code in the FUNCTION_BLOCK" if signature != "ABSTRACT" else
                         "An ABSTRACT property has no code. Write the code in the blocks that extend this one")
            self.expect_kw(end)
            setattr(node, part, Node("accessor", tok.line, decls=decls, body=body))
        if node.get is None and node.set is None:
            self.err(f"Property '{name.text}' needs GET ... END_GET, SET ... END_SET or both")
        self.expect_kw("END_PROPERTY")
        return node

    # ── statements ───────────────────────────────────────────────────────
    def parse_statements(self, stop):
        out = []
        while not stop():
            if self.peek().kind == "eof":
                self.err("Unexpected end of file (missing END_xxx?)")
            s = self.parse_statement()
            if s is not None:
                out.append(s)
        return out

    def parse_statement(self):
        t = self.peek()
        if t.kind == "op" and t.text == ";":
            self.next()
            return None
        if t.kind != "id":
            self.err(f"Unexpected '{t.text}' — expected a statement")
        u = t.u
        if u == "IF":
            return self.parse_if()
        if u == "CASE":
            return self.parse_case()
        if u == "FOR":
            return self.parse_for()
        if u == "WHILE":
            self.next()
            cond = self.parse_expr()
            self.expect_kw("DO")
            body = self.parse_statements(lambda: self.is_kw("END_WHILE"))
            self.expect_kw("END_WHILE"); self.accept_op(";")
            return Node("while", t.line, cond=cond, body=body)
        if u == "REPEAT":
            self.next()
            body = self.parse_statements(lambda: self.is_kw("UNTIL"))
            self.expect_kw("UNTIL")
            cond = self.parse_expr()
            self.expect_kw("END_REPEAT"); self.accept_op(";")
            return Node("repeat", t.line, cond=cond, body=body)
        if u in ("EXIT", "CONTINUE", "RETURN"):
            self.next(); self.expect_op(";")
            return Node(u.lower(), t.line)
        if u in RESERVED and u not in ("THIS", "SUPER"):
            self.err(f"Unexpected keyword '{t.text}'")
        # assignment or call
        des = self.parse_designator()
        if self.accept_op("("):
            args = self.parse_args()
            self.expect_op(";")
            return Node("callstmt", t.line, callee=des, args=args)
        if self.accept_op(":="):
            e = self.parse_expr()
            self.expect_op(";")
            return Node("assign", t.line, target=des, expr=e)
        self.err(f"Expected ':=' or '(' after '{t.text}' but found '{self.peek().text}'")

    def parse_if(self):
        line = self.next().line
        branches = []
        cond = self.parse_expr()
        self.expect_kw("THEN")
        body = self.parse_statements(lambda: self.is_kw("ELSIF", "ELSE", "END_IF"))
        branches.append((cond, body))
        else_ = None
        while True:
            if self.accept_kw("ELSIF"):
                cond = self.parse_expr()
                self.expect_kw("THEN")
                body = self.parse_statements(lambda: self.is_kw("ELSIF", "ELSE", "END_IF"))
                branches.append((cond, body))
            elif self.accept_kw("ELSE"):
                else_ = self.parse_statements(lambda: self.is_kw("END_IF"))
            else:
                break
        self.expect_kw("END_IF"); self.accept_op(";")
        return Node("if", line, branches=branches, else_=else_)

    def at_case_label(self):
        """Look ahead: is the next thing a CASE selector list ending in ':' ?"""
        j, depth = self.i, 0
        while True:
            t = self.t[j]
            if t.kind == "eof":
                return False
            if t.kind == "op":
                if t.text in ("(", "["):
                    depth += 1
                elif t.text in (")", "]"):
                    depth -= 1
                elif depth == 0:
                    if t.text == ":":
                        return True
                    if t.text in (":=", ";", "=>"):
                        return False
            elif t.kind == "id" and t.u in RESERVED and t.u not in ("MOD", "AND", "OR", "XOR", "NOT"):
                return False
            j += 1

    def parse_case(self):
        line = self.next().line
        expr = self.parse_expr()
        self.expect_kw("OF")
        branches, else_ = [], None
        stop = lambda: self.at_case_label() or self.is_kw("ELSE", "END_CASE")
        while not self.is_kw("ELSE", "END_CASE"):
            if not self.at_case_label():
                self.err(f"Expected a CASE selector (e.g. '1:' or 'IDLE:') but found '{self.peek().text}'")
            sels = []
            while True:
                lo = self.parse_expr()
                if self.accept_op(".."):
                    hi = self.parse_expr()
                    sels.append(("range", lo, hi))
                else:
                    sels.append(("val", lo, None))
                if not self.accept_op(","):
                    break
            self.expect_op(":")
            body = self.parse_statements(stop)
            branches.append((sels, body))
        if self.accept_kw("ELSE"):
            else_ = self.parse_statements(lambda: self.is_kw("END_CASE"))
        self.expect_kw("END_CASE"); self.accept_op(";")
        return Node("case", line, expr=expr, branches=branches, else_=else_)

    def parse_for(self):
        line = self.next().line
        var = self.parse_designator()
        self.expect_op(":=")
        start = self.parse_expr()
        self.expect_kw("TO")
        end = self.parse_expr()
        step = self.parse_expr() if self.accept_kw("BY") else None
        self.expect_kw("DO")
        body = self.parse_statements(lambda: self.is_kw("END_FOR"))
        self.expect_kw("END_FOR"); self.accept_op(";")
        return Node("for", line, var=var, start=start, end=end, step=step, body=body)

    # ── expressions ──────────────────────────────────────────────────────
    def parse_designator(self):
        if self.is_kw("THIS", "SUPER"):                    # THIS^.nValue; without ^ in the third edition of the standard
            t = self.next()
            self.accept_op("^")
            node = Node("self", t.line, base=t.u == "SUPER", text=t.text, col=t.col)
        else:
            t = self.ident()
            node = Node("var", t.line, name=t.u, text=t.text, col=t.col)
        while True:
            if self.accept_op("."):
                m = self.ident()
                node = Node("member", m.line, obj=node, name=m.u, text=m.text, col=m.col)
            elif self.is_op("["):
                b = self.next()
                idx = [self.parse_expr()]
                while self.accept_op(","):
                    idx.append(self.parse_expr())
                self.expect_op("]")
                node = Node("index", b.line, obj=node, idx=idx, col=b.col)
            else:
                return node

    def parse_args(self):
        args = []
        if self.accept_op(")"):
            return args
        while True:
            t, t2 = self.peek(), self.peek(1)
            if t.kind == "id" and t2.kind == "op" and t2.text == ":=":
                self.next(); self.next()
                args.append((t.u, self.parse_expr(), False))
            elif t.kind == "id" and t2.kind == "op" and t2.text == "=>":
                self.next(); self.next()
                args.append((t.u, self.parse_designator(), True))
            else:
                args.append((None, self.parse_expr(), False))
            if not self.accept_op(","):
                break
        self.expect_op(")")
        return args

    def parse_expr(self):
        return self._binary(0)

    # precedence levels, lowest first (IEC 61131-3 table 71)
    _LEVELS = [("kw", ("OR",)), ("kw", ("XOR",)), ("kwop", ("AND", "&")),
               ("op", ("=", "<>")), ("op", ("<", ">", "<=", ">=")),
               ("op", ("+", "-")), ("kwop", ("*", "/", "MOD"))]

    def _binary(self, lvl):
        if lvl == len(self._LEVELS):
            return self.parse_unary()
        _, ops = self._LEVELS[lvl]
        left = self._binary(lvl + 1)
        while True:
            t = self.peek()
            hit = (t.kind == "op" and t.text in ops) or (t.kind == "id" and t.u in ops)
            if not hit:
                return left
            self.next()
            op = "AND" if t.text == "&" else t.u
            right = self._binary(lvl + 1)
            left = Node("bin", t.line, op=op, l=left, r=right, col=t.col)

    def parse_unary(self):
        t = self.peek()
        if t.kind == "op" and t.text == "-":
            self.next()
            e = self.parse_unary()
            if e.k == "num":
                return Node("num", t.line, val=-e.val, real=e.real)
            return Node("unary", t.line, op="neg", e=e)
        if t.kind == "op" and t.text == "+":
            self.next()
            return self.parse_unary()
        if t.kind == "id" and t.u == "NOT":
            self.next()
            return Node("unary", t.line, op="not", e=self.parse_unary())
        return self.parse_power()

    def parse_power(self):
        left = self.parse_primary()
        if self.is_op("**"):
            t = self.next()
            right = self.parse_unary()
            return Node("bin", t.line, op="**", l=left, r=right, col=t.col)
        return left

    def typed_literal(self):
        """INT#5, WORD#16#00FF, BOOL#1, STRING#'abc', Color#Red"""
        name, mark = self.next(), self.next()
        t = self.peek()
        if mark.pos != name.pos + len(name.text) or t.pos != mark.pos + 1:
            self.err(f"Write a typed value without spaces, for example {name.text}#5", mark)
        ty = TYPE_NAMES.get(name.u, name.u)
        if t.kind == "id" and t.u not in ("TRUE", "FALSE"):
            self.next()
            return Node("member", t.line, obj=Node("var", name.line, name=name.u, text=name.text, col=name.col),
                        name=t.u, text=t.text, col=t.col, enum_only=True)
        sign = self.next().text if self.is_op("-", "+") else ""
        t = self.next()
        val = {"TRUE": True, "FALSE": False}[t.u] if t.kind == "id" and t.u in ("TRUE", "FALSE") else t.val
        if t.kind not in ("int", "real", "str", "id") or sign and t.kind not in ("int", "real") or t.kind == "id" and sign:
            self.err(f"Expected a value after {name.text}#", t)
        return Node("typed", name.line, type=ty, val=-val if sign == "-" else val, col=name.col,
                    text=f"{name.text}#{sign}{t.text}")

    def parse_primary(self):
        t = self.peek()
        if t.kind == "id" and self.peek(1).kind == "op" and self.peek(1).text == "#":
            return self.typed_literal()
        if t.kind == "date":
            self.next(); return Node("date", t.line, type=t.val[0], val=t.val[1])
        if t.kind == "id" and t.u in ("AND", "OR", "XOR", "MOD") and self.peek(1).text == "(":      # AND(a, b, c)
            self.next(); self.next()
            return Node("call", t.line, callee=Node("var", t.line, name=t.u, text=t.text, col=t.col),
                        args=self.parse_args(), col=t.col)
        if t.kind == "int":
            self.next(); return Node("num", t.line, val=t.val, real=False)
        if t.kind == "real":
            self.next(); return Node("num", t.line, val=t.val, real=True)
        if t.kind == "time":
            self.next(); return Node("time", t.line, val=t.val)
        if t.kind == "str":
            self.next(); return Node("str", t.line, val=t.val)
        if t.kind == "op" and t.text == "(":
            self.next()
            e = self.parse_expr()
            self.expect_op(")")
            return e
        if t.kind == "id":
            if t.u in ("TRUE", "FALSE"):
                self.next(); return Node("bool", t.line, val=(t.u == "TRUE"))
            if t.u in RESERVED and t.u not in ("THIS", "SUPER"):
                self.err(f"Unexpected keyword '{t.text}' in expression")
            des = self.parse_designator()
            if self.accept_op("("):
                args = self.parse_args()
                return Node("call", t.line, callee=des, args=args, col=t.col)
            return des
        self.err(f"Unexpected '{t.text}' in expression")


def parse_st(src):
    return Parser(lex(src)).parse()


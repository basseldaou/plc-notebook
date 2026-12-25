"""Answers the library sidebar: lists blocks, and works out how a block gets into the notebook.

The sidebar sends the cells of the notebook and carries out the changes that come back. Places in a cell are counted
as JavaScript does (UTF-16).
"""
import re

from .blocks import KINDS, UserLibrary, units, uses_line, words
from .catalog import STATEMENTS, catalog
from .engine import STError, lex
from .engine.library import BUILTINS, PRIM_ALL, PRIM_INT, STD_FBS
from .engine.parser import MODIFIERS, RESERVED, VAR_SECTIONS
from .project import CellError, split_cell
from .recipe_book import FOLDER as RECIPE_FOLDER, RecipeBook
from .recipes import recipe_text
from .runtime import RuntimeFault

VALUES = {"BOOL": "FALSE", "TIME": "T#1s", "LTIME": "T#1s", "REAL": "0.0", "LREAL": "0.0", "STRING": "''"}
PIN_VALUES = {"Velocity": "100.0", "Distance": "100.0", "VelFactor": "1.0", "RatioNumerator": "1", "RatioDenominator": "1",
              "PV": "10", "MasterScaling": "1.0", "SlaveScaling": "1.0", "CamTableID": "1", "MaxVelocity": "1000.0",
              "ENABLE": "TRUE"}
# Motion inputs that have a sensible initial value are left out, so that a call stays short.
OPTIONAL = {"Acceleration", "Deceleration", "Jerk", "Relative", "Modulo", "MaxAcceleration", "SoftLimitEnable",
            "SoftLimitNegative", "SoftLimitPositive", "HomingVelocity", "SimHomePosition", "SimLag", "SimFault",
            "MasterOffset", "SlaveOffset", "MasterScaling", "SlaveScaling", "MasterAbsolute", "SlaveAbsolute", "Linear"}
OPENERS = {"THEN", "ELSE", "DO", "REPEAT"}
CLOSERS = {"END_IF", "END_CASE", "END_FOR", "END_WHILE", "END_REPEAT", "END_VAR"}
SKELETON = "PROGRAM PLC_PRG\nVAR\nEND_VAR\n\nEND_PROGRAM"
_COMMENT = re.compile(r"\(\*.*?\*\)|//[^\n]*", re.S)
_NO_CODE = re.compile(r"'(?:\$.|[^'$\n])*'|(\(\*.*?\*\)|//[^\n]*)", re.S)
# Words and signs in front of a value, and behind one
_BEFORE = {":=", "(", "[", ",", "+", "-", "*", "/", "**", "=", "<", ">", "<=", ">=", "<>", "&", "AND", "OR", "XOR", "NOT", "MOD",
           "IF", "ELSIF", "WHILE", "UNTIL", "CASE", "TO", "BY"}
_BEHIND = {";", ")", "]", ",", "+", "-", "*", "/", "**", "=", "<", ">", "<=", ">=", "<>", "&", "AND", "OR", "XOR", "MOD",
           "THEN", "DO", "OF", "TO", "BY"}
_USES = re.compile(r"^[ \t]*USES\s+[A-Za-z_][^;]*;", re.I | re.M)


def to_js(text, at):
    return len(text[:at].encode("utf-16-le")) // 2


def from_js(text, at):
    return len(text.encode("utf-16-le")[:2 * at].decode("utf-16-le", "ignore"))


def _end(tok):
    return tok.pos + len(tok.text)


def _line_end(text, start, limit):
    """End of the line, but not inside a comment and not behind limit."""
    masked = _COMMENT.sub(lambda m: " " * len(m[0]), text[start:limit])
    at = masked.find("\n")
    return start + at if at >= 0 else start + len(masked.rstrip())


def _in_comment(text, at, line_end=False):
    """line_end: at is the end of a line, so a // comment ends there."""
    return any(m.start() < at < m.end() or not line_end and m[1].startswith("//") and at == m.end()
               for m in _NO_CODE.finditer(text) if m[1])


def _indent(text, at):
    line = text[text.rfind("\n", 0, at) + 1:]
    return line[:len(line) - len(line.lstrip(" \t"))]


class Pou:
    """A part of a cell that holds code, seen by an editor: works on the text, also when the code has errors."""

    def __init__(self, text, toks, first, last):
        self.text, self.toks, self.head, self.end = text, toks, toks[first], toks[last]
        self.home = self                             # where blocks are declared: for a method, its function block
        self.ends = {}                               # VAR, VAR_STAT -> END_VAR of that block
        self.vars = []                               # [(name, type)]
        i = first + 1
        if self.head.u not in ("GET", "SET"):        # these have no name
            while toks[i].u in MODIFIERS and toks[i + 1].kind == "id" and toks[i + 1].u not in RESERVED:
                i += 1
            i += 1
        if toks[i].u == "EXTENDS":
            i += 2
            while toks[i].text == ",":
                i += 2
        if toks[i].u == "IMPLEMENTS":
            i += 2
            while toks[i].text == ",":
                i += 2
        elif toks[i].text == ":" and self.head.u in ("FUNCTION", "METHOD"):
            i += 1
            while toks[i].u == "ARRAY":
                while toks[i].u != "OF" and i < last:
                    i += 1
                i += 1
            i += 4 if toks[i].u in ("STRING", "WSTRING") and toks[i + 1].text in ("[", "(") else 1
        header = toks[i - 1]
        while toks[i].u in VAR_SECTIONS:
            section = toks[i].u if toks[i + 1].u not in ("CONSTANT", "RETAIN", "PERSISTENT", "NON_RETAIN") else None
            names = []
            while toks[i].u != "END_VAR" and i < last:
                t = toks[i]
                if t.text == ";":
                    names = []
                elif t.text == ":":
                    self.vars += [(n, toks[i + 1].u) for n in names]
                    names = []
                elif t.kind == "id" and t.u not in RESERVED:
                    names.append(t.text)
                i += 1
            header = toks[i]
            self.ends[section] = toks[i]
            i += 1
        self.header = self.start = header            # start: the code begins behind it
        behind = header
        self.body, member = [], None                 # tokens of the code, without methods and properties
        for t in toks[i:last]:
            if member:
                if t.u == member:
                    member, behind = None, t
            elif t.u in ("METHOD", "PROPERTY"):
                member = "END_" + t.u
            else:
                if not self.body:                    # methods may stand in front of the code
                    self.start = behind
                self.body.append(t)

    def declare(self, lines, section="VAR"):
        """-> (place, text) that adds declarations"""
        if section in self.ends:
            at = self.ends[section].pos
            start = self.text.rfind("\n", 0, at) + 1
            if not self.text[start:at].strip():
                pad = self.text[start:at] + "    "
                above = self.text.rfind("\n", 0, max(start - 1, 0)) + 1
                there = self.text[above:start - 1]
                if 0 < above < start and not there.strip():          # an empty line is waiting for it
                    return start - 1, (pad if not there else "") + ("\n" + (there or pad)).join(lines)
                return start, "".join(f"{pad}{line}\n" for line in lines)
            return at, " ".join(lines) + " "
        at = _line_end(self.text, _end(self.header), self._after(self.header))
        pad = _indent(self.text, self.head.pos)
        return at, f"\n{pad}{section}\n" + "".join(f"{pad}    {line}\n" for line in lines) + f"{pad}END_VAR"

    def _after(self, tok):
        """Where the token after tok begins."""
        t = self.toks[self.toks.index(tok) + 1]
        return t.pragmas[0][1] if t.pragmas else t.pos

    def place(self, cursor):
        """The token after which a new statement goes: below the cursor, or at the end of the code."""
        body = self.body
        if not body:
            return self.start
        if not _end(self.header) <= cursor <= self.end.pos:
            return body[-1]
        line_end = self.text.find("\n", cursor)
        line_end = len(self.text) if line_end < 0 else line_end
        k = max((i for i, t in enumerate(body) if t.pos < max(line_end, cursor)), default=None)
        if k is None:
            return self.start
        while k + 1 < len(body) and body[k].text not in (";", ":") and body[k].u not in OPENERS | CLOSERS:
            k += 1                                   # not in the middle of a statement
        return body[k]

    def _pad(self, last):
        """Indentation of a statement after the token last."""
        if last is self.start:
            return _indent(self.text, self.head.pos)
        if last.text == ":":                         # a label of CASE
            return _indent(self.text, last.pos) + "    "
        k = self.body.index(last)                    # the line where the statement above begins
        while k and self.body[k - 1].text not in (";", ":") and self.body[k - 1].u not in OPENERS | CLOSERS:
            k -= 1
        inside = last.u in OPENERS
        return _indent(self.text, self.body[k].pos) + ("    " if inside else "")

    def _empty_line(self, cursor):
        """If the cursor is in an empty line between two statements -> (token before it, the line)"""
        start = self.text.rfind("\n", 0, cursor) + 1
        end = self.text.find("\n", cursor)
        if end < 0 or self.text[start:end].strip() or not _end(self.header) <= start <= self.end.pos:
            return None
        if _in_comment(self.text, start):
            return None
        last = [t for t in self.toks if t.kind != "eof" and t.pos < start][-1]
        known = last is self.start or last in self.body and (last.text in (";", ":") or last.u in OPENERS | CLOSERS)
        return (last, start, end) if known else None

    def _fill(self, last, start, end, lines):
        there = self.text[start:end]
        pad = there or self._pad(last)
        return end, (pad if not there else "") + ("\n" + pad).join(lines)

    def statement(self, cursor, lines):
        """-> (place, text) that adds statements"""
        empty = self._empty_line(cursor)
        if empty:
            return self._fill(*empty, lines)
        last = self.place(cursor)
        after = self._after(last)
        at, gap = _line_end(self.text, _end(last), after), "\n\n" if last is self.start else "\n"
        below = self.text.find("\n", cursor)
        if at < cursor < after and 0 <= below < after and not _in_comment(self.text, below, True):
            at, gap = below, "\n"                    # the cursor is in a comment line below the statement
        pad = self._pad(last)
        tail = "\n" if "\n" not in self.text[at:after] else ""
        return at, gap + "\n".join(pad + line for line in lines) + tail

    def value(self, cursor, chosen):
        """If a value belongs at the cursor, or one is selected -> (start, end, space before, space behind)"""
        toks, first = self.toks, self.toks.index(self.start)
        body = {id(t) for t in self.body}
        for k in range(first + 1, len(toks) - 1):
            before, t, behind = toks[k - 1], toks[k], toks[k + 1]
            if id(t) in body and (t.pos, _end(t)) == chosen and before.u in _BEFORE and t.kind != "op" and t.u not in RESERVED and (
                    behind.u in _BEHIND):
                return *chosen, "", ""
            if _end(before) <= cursor <= t.pos and id(before) in body:
                if before.text == "(" and t.text == ")" and toks[k - 2].kind == "id" and toks[k - 2].u not in BUILTINS:
                    return None                      # timer() has names for its inputs, or needs none
                free = t.u in _BEHIND or "\n" in self.text[cursor:t.pos] or t.u.startswith("END_")
                if before.u in _BEFORE and free and not _in_comment(self.text, cursor):
                    return (cursor, cursor, " " if cursor == _end(before) and before.text not in ("(", "[") else "",
                            " " if cursor == t.pos and t.kind == "id" else "")
        return None


class Parts:
    """The parts of a cell that can hold statements, as numbers of their first and last token."""

    def __init__(self, text):
        self.text, self.toks = text, lex(text)
        self.units, self.members, self.interfaces, self.missing = [], [], [], None
        toks, i = self.toks, 0
        while i < len(toks) - 1:
            t, end = toks[i], None
            if t.kind == "id" and t.u in ("CONFIGURATION", "INTERFACE", "PROGRAM", "FUNCTION_BLOCK", "FUNCTION") and (
                    toks[i + 1].kind == "id"):
                end = self._close(i, len(toks))
                if end and t.u == "INTERFACE":
                    self.interfaces.append((i, end))
                elif end and t.u != "CONFIGURATION":             # that one names programs, but holds no code
                    self.units.append((i, end))
                    if t.u == "FUNCTION_BLOCK":
                        self._members(i, end)
            i = end + 1 if end else i + 1

    def _close(self, i, limit):
        """The END_ of the part that begins at token i. None if another one of its kind begins before."""
        word = self.toks[i].u
        for j in range(i + 1, limit):
            t = self.toks[j]
            if t.u == "END_" + word:
                return j
            if t.u == word and self.toks[j - 1].text != "." and self.toks[j + 1].kind == "id":
                break
        self.missing = self.missing or f"END_{word}"
        return None

    def _members(self, first, last):
        i = first + 2
        while i < last:
            t, end = self.toks[i], None
            if t.u in ("METHOD", "PROPERTY") and self.toks[i - 1].text != "." and self.toks[i + 1].kind == "id":
                end = self._close(i, last)
                if end and t.u == "METHOD":
                    self.members.append((i, end))
                elif end:
                    k = i + 1
                    while k < end:                               # GET ... END_GET SET ... END_SET
                        stop = self._close(k, end) if self.toks[k].u in ("GET", "SET") else None
                        if stop:
                            self.members.append((k, stop))
                        k = stop + 1 if stop else k + 1
            i = end + 1 if end else i + 1

    def at(self, cursor):
        """The innermost part around the cursor, or else the nearest one above it, or below."""
        toks = self.toks

        def around(parts):
            return next(((i, j) for i, j in parts if toks[i].pos <= cursor <= _end(toks[j])), None)
        unit = around(self.units)
        if unit is None:
            if around(self.interfaces):
                raise CellError("An INTERFACE has no code. Click into a PROGRAM, FUNCTION_BLOCK or FUNCTION")
            if self.missing:
                raise CellError(f"{self.missing} is missing in this cell. Add it, then insert again")
            if not self.units:
                return None
            unit = ([u for u in self.units if toks[u[1]].pos < cursor] or self.units[:1])[-1]
        part = Pou(self.text, toks, *unit)
        member = around(self.members)
        if member:
            home, part = part, Pou(self.text, toks, *member)
            part.home = home
        return part


def instance_name(block, used):
    """s_fbTimer, s_fbMotor, s_eColor, ...: static, then the type, as in the rules of the wiki."""
    kind = re.match(r"(FB|MC|E|I|T|ST)_", block, flags=re.I)
    base = block[kind.end():] if kind else block
    base = {"TON": "Timer", "TOF": "Timer", "TP": "Pulse", "CTU": "Counter", "CTD": "Counter", "CTUD": "Counter",
            "R_TRIG": "Edge", "F_TRIG": "Edge", "SR": "Memory", "RS": "Memory", "AXIS_REF": "Axis",
            "MC_CAM_REF": "Cam"}.get(block.upper(), base)
    base = "s_" + {"E_": "e", "I_": "ip", "ST_": "st"}.get(kind[0].upper() if kind else "", "fb") + base[:1].upper() + base[1:]
    taken = used | RESERVED | set(STD_FBS) | set(BUILTINS) | PRIM_ALL | {"USES"}
    name, i = base, 2
    while name.upper() in taken:
        name, i = f"{base}{i}", i + 1
    return name


class Librarian:
    def __init__(self, folder, recipes=None, plc=None):
        self.user = UserLibrary(folder)
        self.recipes = recipes or RecipeBook(self.user.folder.with_name(RECIPE_FOLDER))
        self.plc = plc                               # function(op, **args): asks the PLC of the notebook

    def handle(self, request):
        """-> dict(ok, result or error)"""
        try:
            action = getattr(self, "do_" + str(request.get("op")), None)
            if action is None:
                raise CellError("Unknown request. Run 'python -m plc_notebook install' and reload the page")
            return dict(ok=True, result=action(request))
        except STError as e:
            return dict(ok=False, error=f"Line {e.line}: {e.msg}")
        except (CellError, RuntimeFault) as e:
            return dict(ok=False, error=str(e))
        except OSError as e:
            return dict(ok=False, error=f"The library folder cannot be changed: {e}")
        except Exception as e:                       # the sidebar must always get an answer
            return dict(ok=False, error=f"Internal error: {type(e).__name__}: {e}")

    def do_list(self, _):
        return dict(catalog(), statements=[dict(id=i, label=label) for i, (label, _) in STATEMENTS.items()], user=[self.user.describe(n) for n in self.user.names()],
                    folder=str(self.user.folder.resolve()),
                    recipes=[self.recipes.describe(n) for n in self.recipes.names()])

    def do_describe(self, r):
        return self.user.describe(r["name"], r["version"])

    def do_save(self, r):
        cell = r["cells"][r["active"]]
        if not cell["code"]:
            raise CellError("Click into the cell that contains the block")
        saved = self.user.save(cell["source"], self._uses(r["cells"]))
        return dict(name=saved[-1][0], message=". ".join(f"Saved {n} V{v}" if new else f"{n} V{v} is unchanged"
                                                          for n, v, new in saved))

    def do_copy(self, r):
        self.user.copy(r["name"], r["version"], r["new"])
        return dict(name=r["new"], message=f"{r['new']} V1 is a copy of {r['name']} V{r['version']}")

    def do_rename(self, r):
        self.user.rename(r["name"], r["new"])
        return dict(name=r["new"], message=f"{r['name']} is now {r['new']}. Notebooks that use it need the new name")

    def do_delete(self, r):
        self.user.delete(r["name"])
        return dict(message=f"{r['name']} is deleted")

    # -- recipes -------------------------------------------------------------------
    def _values(self, name, version):
        """-> (Recipe, answer of the PLC: rows of [present value, same, problem])"""
        recipe, _ = self.recipes.load(name, version)
        return recipe, self.plc("compare", items=recipe.writes())

    @staticmethod
    def _said(saved):
        return ". ".join(f"Saved {n} V{v}" if new else f"{n} V{v} is unchanged" for n, v, new in saved)

    def do_recipe_describe(self, r):
        """against: None, "plc" or a version"""
        name, version, against = r["name"], r["version"], r.get("against")
        info = self.recipes.describe(name, version)
        if against is None or info.get("error"):
            return info
        if against != "plc":
            return dict(info, against=f"V{against}", rows=self.recipes.compare(name, version, int(against)))
        recipe, answer = self._values(name, version)
        return dict(info, against=f"PLC {answer['info']['name']}",
                    rows=[dict(name=i.path, value=i.value, other=None if problem else now, same=same, problem=problem)
                          for i, (now, same, problem) in zip(recipe.items, answer["rows"])])

    def do_recipe_load(self, r):
        recipe, version = self.recipes.load(r["name"], r["version"])
        try:
            self.plc("write", items=recipe.writes())
        except RuntimeFault as e:
            raise CellError(f"{recipe.name} V{version} is not loaded, and no value was changed:\n{e}") from None
        plc = self.plc("read", paths=[])["name"]
        return dict(part="recipes", name=recipe.name, version=version,
                    message=f"Loaded {recipe.name} V{version} into PLC {plc}: {len(recipe.items)} values")

    def do_recipe_save(self, r):
        cell = r["cells"][r["active"]]
        if not cell["code"]:
            raise CellError("Click into the cell that contains the RECIPE")
        saved = self.recipes.save(cell["source"])
        return dict(part="recipes", name=saved[-1][0], message=self._said(saved))

    def do_recipe_read(self, r):
        """The present values of the PLC, as a new version or as a new recipe"""
        recipe, answer = self._values(r["name"], r["version"])
        wrong = [problem for _, _, problem in answer["rows"] if problem]
        if wrong:
            raise CellError("Nothing is saved. PLC {} does not have all values:\n{}".format(answer["info"]["name"], "\n".join(wrong)))
        values = {i.path.upper(): now for i, (now, same, _) in zip(recipe.items, answer["rows"]) if not same}
        saved = self.recipes.keep_values(r["name"], r["version"], r["new"], values)
        return dict(part="recipes", name=saved[0], message=self._said([saved]) + f" with the values of PLC {answer['info']['name']}")

    def do_recipe_restore(self, r):
        saved = self.recipes.restore(r["name"], r["version"])
        return dict(part="recipes", name=saved[0], message=self._said([saved]) + (f". It has the values of V{r['version']}" if saved[2] else ""))

    def do_recipe_copy(self, r):
        self.recipes.copy(r["name"], r["version"], r["new"])
        return dict(part="recipes", name=r["new"], message=f"{r['new']} V1 is a copy of {r['name']} V{r['version']}")

    def do_recipe_rename(self, r):
        self.recipes.rename(r["name"], r["new"])
        return dict(part="recipes", name=r["new"], message=f"{r['name']} is now {r['new']}. Notebooks that use it need the new name")

    def do_recipe_delete(self, r):
        self.recipes.delete(r["name"])
        return dict(part="recipes", message=f"{r['name']} is deleted")

    def do_recipe_edit(self, r):
        info = self.recipes.describe(r["name"], r["version"])
        at = min(r["active"] + 1, len(r["cells"]))
        return self._reply({}, [dict(at=at, source=info["source"])], ("new", 0),
                           f"{info['name']} V{info['version']} is in a new cell. Change it, run it, then save it")

    def do_recipe_new(self, r):
        """A cell with all settings of the PLC"""
        self.recipes.check_new_name(r["new"])
        answer = self.plc("setpoints")
        if not answer["rows"]:
            raise CellError(f"PLC {answer['info']['name']} has no settings: its program gives a value to every variable. "
                            "Declare a variable that the program only reads, for example s_fVolume : REAL := 500.0;")
        at = min(r["active"] + 1, len(r["cells"]))
        return self._reply({}, [dict(at=at, source=recipe_text(r["new"], answer["rows"]))], ("new", 0),
                           f"{r['new']} has all settings of PLC {answer['info']['name']}. Delete the lines you do not need, then save it")

    # -- into the notebook ---------------------------------------------------------
    @staticmethod
    def _uses(cells):
        found = {}
        for c in cells:
            if c["code"]:
                for m in _USES.finditer(c["source"]):
                    try:
                        found |= dict(x.uses for x in split_cell(m[0])[0])
                    except CellError:
                        pass
        return found

    @staticmethod
    def _declared(cells):
        found = set()
        for c in cells:
            if c["code"]:
                try:
                    found |= {n.upper() for kind, n, _ in units(c["source"]) if kind in KINDS}
                except CellError:
                    pass
        return found

    def _pin(self, cells, wanted):
        """Write the versions into the USES line of the notebook. -> (changed cells, new cell or None)"""
        have = {n.upper(): v for n, v in self._uses(cells).items()}
        changed, missing = {}, []
        for name, version in wanted:
            if have.get(name.upper()) == version:
                continue
            if name.upper() not in have:
                missing.append((name, version))
                continue
            for i, c in enumerate(cells):
                if c["code"]:
                    old = changed.get(i, c["source"])
                    new = _USES.sub(lambda m: re.sub(rf"\b({re.escape(name)}\s+)V\d+", rf"\g<1>V{version}", m[0],
                                                     flags=re.I | re.A), old)
                    if new != old:
                        changed[i] = new
        if missing:
            for i, c in enumerate(cells):
                m = _USES.search(changed.get(i, c["source"])) if c["code"] else None
                if m:
                    text = changed.get(i, c["source"])
                    add = "".join(f", {n} V{v}" for n, v in missing)
                    changed[i] = text[:m.end() - 1].rstrip() + add + text[m.end() - 1:]
                    return changed, None
            first = next((i for i, c in enumerate(cells) if c["code"]), len(cells))
            return changed, dict(at=first, source=uses_line(missing))
        return changed, None

    def _reply(self, changed, added, focus, message, ranges=(), text=""):
        """focus: ("cell" or "new", index). Positions refer to the notebook before the change."""
        added = sorted(added, key=lambda a: a["at"])
        index = None
        if focus:
            kind, at = focus
            index = at + sum(a["at"] <= at for a in added) if kind == "cell" else added[at]["at"] + at
        return dict(cells=[dict(index=i, source=s) for i, s in changed.items()], added=added, focus=index,
                    ranges=[[to_js(text, a), to_js(text, b)] for a, b in ranges], message=message)

    def do_use(self, r):
        """Change the version that the notebook uses."""
        name = self.user.spelling(r["name"])
        self.user.load(name, r["version"])
        changed, new = self._pin(r["cells"], [(name, r["version"])])
        if not changed and not new:
            return self._reply({}, [], None, f"The notebook already uses {name} V{r['version']}")
        return self._reply(changed, [new] if new else [], None,
                           f"The notebook now uses {name} V{r['version']}. Run the USES cell")

    def do_edit(self, r):
        """The block as a new cell, to change, test and save it."""
        cells = r["cells"]
        info = self.user.describe(r["name"], r["version"])
        needs = [tuple(n.rsplit(" V", 1)) for n in info.get("needs", ())]
        local = self._declared(cells)
        have = {n.upper() for n in self._uses(cells)} | local
        changed, new = self._pin(cells, [(n, int(v)) for n, v in needs if n.upper() not in have])
        at = min(r["active"] + 1, len(cells))
        added = ([new] if new else []) + [dict(at=at, source=info["source"])]
        note = " It replaces the declaration in the other cell when you run it." if info["name"].upper() in local else ""
        return self._reply(changed, added, ("new", len(added) - 1),
                           f"{info['name']} V{info['version']} is in a new cell. Change it, run it, then save it.{note}")

    @staticmethod
    def _into(r, what, section="VAR"):
        """-> (part of the cell to write into, cursor, new cells, focus). Without any program, there will be one."""
        cells, i = r["cells"], r["active"]
        cell = cells[i] if 0 <= i < len(cells) else dict(code=False, source="")
        text = cell["source"] if cell["code"] else ""
        cursor = from_js(text, r["cursor"])
        part = Parts(text).at(cursor)
        if part:
            return part, cursor, [], ("cell", i)
        if any(re.search(r"^\s*END_PROGRAM\b", c["source"], re.I | re.M) for c in cells if c["code"]):
            raise CellError(f"Click into the code of a PROGRAM, FUNCTION_BLOCK or FUNCTION first. The {what} goes there")
        new = SKELETON.replace("VAR\n", section + "\n", 1)
        part = Parts(new).at(len(new))
        if cell["code"] and not cell["source"].strip():
            return part, len(new), [], ("cell", i)               # an empty cell is waiting for it
        return part, len(new), [dict(at=min(i + 1, len(cells)), source="")], ("new", 0)

    def do_statement(self, r):
        """IF, CASE, FOR, ... at the cursor"""
        label, code = STATEMENTS[r["statement"]]
        part, cursor, added, focus = self._into(r, "statement", "VAR_TEMP" if "${i}" in code else "VAR")
        mark, name = re.search(r"\$\{(\w+)\}", code), None
        edits = []
        if mark[1] == "i":                           # a loop needs a variable
            name = next((n for n, t in part.vars if re.fullmatch(r"[IJK]|([ST]_)?NINDEX\d*", n.upper()) and t in PRIM_INT
                         and not self._loops_with(part, cursor, n)), None)
            code = code.replace("${i}", name or "${i}")
            if name:
                mark = None
            else:
                used = {t.u for t in part.toks if t.kind == "id"}
                name = next(n for n in ["t_nIndex", *(f"t_nIndex{x}" for x in range(2, 10_000))] if n.upper() not in used)
                code = code.replace("${i}", name)
                # In a FUNCTION or METHOD every VAR is temporary, and VAR_TEMP is not allowed there
                edits = [part.declare([f"{name} : INT;"], "VAR_TEMP" if part.head.u in ("PROGRAM", "FUNCTION_BLOCK") else "VAR")]
        else:
            name = mark[1]
            code = code.replace(mark[0], name)
        at, new = part.statement(cursor, code.split("\n"))
        select = rf"\b{name}\b" if mark else r"(?<=TO )10\b"
        hit = re.search(select, new)
        text = part.text[:at] + new + part.text[at:]
        ranges = [(at + hit.start(), at + hit.end())]
        for a, d in edits:                           # always in front of the statement
            text = text[:a] + d + text[a:]
            hit = re.search(rf"\b{name}\b", d)
            ranges = [(a + hit.start(), a + hit.end())] + [(x + len(d), y + len(d)) for x, y in ranges]
        changed = {focus[1]: text} if focus[0] == "cell" else {}
        if added:
            added[0]["source"] = text
        return self._reply(changed, added, focus, f"Inserted {label.replace('&', '')}", ranges, text)

    @staticmethod
    def _loops_with(part, cursor, name):
        """Is the cursor inside a FOR loop that already counts with this variable?"""
        open_ = []
        for k, t in enumerate(part.body):
            if t.pos >= cursor:
                break
            if t.u == "FOR":
                open_.append(part.body[k + 1].u if k + 1 < len(part.body) else "")
            elif t.u == "END_FOR" and open_:
                open_.pop()
        return name.upper() in open_

    def do_insert(self, r):
        cells, name, user = r["cells"], r["name"], r["section"] == "user"
        if user:
            info = self.user.describe(name, r["version"])
            if info.get("error"):
                raise CellError(info["error"])
        else:
            info = next(b for b in catalog()[r["section"]] if b["name"] == name)
        name = info["name"]
        i = r["active"]
        cell = cells[i] if 0 <= i < len(cells) else dict(code=False, source="")
        part, cursor, added, focus = self._into(r, "function" if info["kind"] == "FUNCTION" else "block")
        if info["kind"] == "FUNCTION":
            chosen = tuple(from_js(cell["source"], at) for at in r.get("selected") or (r["cursor"],) * 2)
            result, ranges = self._call(info, part, cursor, chosen if focus[0] == "cell" else None)
        else:
            result, ranges = self._block(info, part, cursor, cells)
        changed, new = {}, None
        if user and name.upper() not in self._declared(cells):
            before = cells
            if focus[0] == "cell":                   # the USES line may stand in the same cell
                before = [dict(c, source=result) if k == i else c for k, c in enumerate(cells)]
            changed, new = self._pin(before, [(name, info["version"])])
            if focus[0] == "cell" and i in changed:
                same = changed.pop(i)                # places behind the USES line move
                start = next(k for k, (a, b) in enumerate(zip(result, same)) if a != b)
                shift = len(same) - len(result)
                ranges = [(a + shift, b + shift) if a >= start else (a, b) for a, b in ranges]
                result = same
        if focus[0] == "cell":
            changed[i] = result
        else:
            added[0]["source"] = result
        if new:
            added = sorted([new, *added], key=lambda a: a["at"])
            if focus[0] == "new":
                focus = ("new", 1)
        message = f"Inserted {name}. " + ("Run the USES cell, then the program" if new else "Run the cell to load it")
        return self._reply(changed, added, focus, message, ranges, result)

    @staticmethod
    def _call(info, part, cursor, chosen):
        """A function where a value is missing or selected, otherwise as a new statement. -> (new text, place to fill in)"""
        call = info.get("call") or f"{info['name']}({', '.join(p['name'] for p in info['inputs'])})"
        text, found = part.text, part.value(cursor, chosen)
        if found:
            start, end, before, behind = found
            new, select = before + call + behind, r"(?<=\()\w+"
        else:
            (start, new), select = part.statement(cursor, [f"result := {call};"]), r"\bresult\b"
            end = start
        hit = re.search(select, new)
        place = (start + hit.start(), start + hit.end()) if hit else (start + len(new.rstrip()),) * 2
        return text[:start] + new + text[end:], [place]

    def _block(self, info, part, cursor, cells):
        """Declaration and call of a block. -> (new text, places of its name)"""
        pou = part.home
        used = {t.u for t in pou.toks if t.kind == "id"}
        for c in cells:
            if c["code"]:
                try:
                    used |= words(c["source"])
                except STError:
                    pass
        own = instance_name(info["name"], used)
        used.add(own.upper())
        lines, taken = [f"{own} : {info['name']};"], []

        def variable(kind, pin):
            """An existing variable of this type, or a new one."""
            name = next((n for n, t in pou.vars if t == kind.upper() and n not in taken), None)
            if name is None:
                name = instance_name(kind if kind.upper() not in PRIM_ALL and not kind.startswith("ARRAY") else pin, used)
                used.add(name.upper())
                points = " := [0.0, 180.0, 360.0]" if pin == "Master" else " := [0.0, 50.0, 0.0]"
                lines.append(f"{name} : ARRAY[1..3] OF LREAL{points};" if kind == "ARRAY OF LREAL" else f"{name} : {kind};")
            taken.append(name)
            return name
        args = []
        for p in info.get("inouts", ()):
            args.append((p["name"], variable(p["type"], p["name"])))
        for p in info["inputs"]:
            kind, pin = p["type"], p["name"]
            if info.get("source") is None and pin in OPTIONAL:
                continue
            if kind.upper() in ("AXIS_REF", "MC_CAM_REF") or kind.startswith("ARRAY"):
                args.append((pin, variable(kind, pin)))
            elif kind.upper() in PRIM_ALL:
                args.append((pin, PIN_VALUES.get(pin) if info.get("source") is None and pin in PIN_VALUES
                             else VALUES.get(kind.upper(), "0")))
        callable_ = info["kind"] == "FUNCTION_BLOCK"
        call = [f"{own}({', '.join(f'{a} := {b}' for a, b in args)});"]
        if len(call[0]) > 100:
            call = [("" if k else own + "(") + ("    " if k else "") + f"{a} := {b}" + (");" if k == len(args) - 1 else ",")
                    for k, (a, b) in enumerate(args)]
        # From the end to the beginning, so that the places stay right.
        # A FUNCTION forgets its VAR after every call, but a block must keep its state.
        section = "VAR_STAT" if pou.head.u == "FUNCTION" else "VAR"
        edits = ([part.statement(cursor, call)] if callable_ else []) + [pou.declare(lines, section)]
        text = pou.text
        places = []
        for at, new in edits:
            text = text[:at] + new + text[at:]
            hit = re.search(rf"\b{own}\b", new)
            places = [(a + len(new), b + len(new)) for a, b in places] + [(at + hit.start(), at + hit.end())]
        return text, sorted(places)

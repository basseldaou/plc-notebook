"""One notebook = one PLC project. Splits cells into declarations and online commands."""
import re
from dataclasses import dataclass, field

from .config import Config, parse_config
from .engine import STCompileError, STError, compile_st, lex, parse_st
from .engine.parser import RESERVED
from .layout import parse_dashboard
from .netlang import parse_network
from .recipes import Recipe, parse_recipe

DECLARATIONS = ("TYPE", "VAR_GLOBAL", "PROGRAM", "FUNCTION_BLOCK", "FUNCTION", "INTERFACE", "CONFIGURATION")
COMMANDS = ("CONNECT", "RUN", "STOP", "STEP", "RESET", "SHOW", "TRACE", "DASHBOARD", "LOAD", "CAPTURE")


class CellError(Exception):
    """A problem to show under the cell, already formatted for the user."""


@dataclass
class Chunk:
    text: str
    line: int                       # first line inside its cell
    keys: set
    kind: str
    label: str = ""                 # "In [3]"
    cell_id: str | None = None
    config: Config | None = None
    uses: tuple | None = None       # (library block, version)
    recipe: Recipe | None = None
    network: dict | None = None


@dataclass
class Command:
    name: str                       # one of COMMANDS, or WRITE
    args: list = field(default_factory=list)
    line: int = 0


def _format(err_line, col, msg, source, label=""):
    lines = source.splitlines()
    where = f"{label}, " if label else ""
    out = [f"{where}line {err_line}: {msg}"]
    if 0 < err_line <= len(lines):
        out.append(f"    {lines[err_line - 1]}")
        if col:
            out.append("    " + " " * (col - 1) + "^")
    return "\n".join(out)


def split_cell(source):
    """-> (chunks, commands); raises CellError with cell line numbers."""
    try:
        return _split(source)
    except STError as e:
        raise CellError(_format(e.line, e.col, e.msg, source)) from None


def _split(source):
    toks = lex(source)
    chunks, commands, i = [], [], 0
    while toks[i].kind != "eof":
        t = toks[i]
        if t.kind == "op" and t.text == ";":
            i += 1
        elif t.kind == "id" and t.u in DECLARATIONS:
            end = "END_VAR" if t.u == "VAR_GLOBAL" else "END_" + t.u
            j = i + 1
            while toks[j].kind != "eof" and toks[j].u != end:
                j += 1
            if toks[j].kind == "eof":
                raise STError(f"{t.u} has no {end}", t.line, t.col)
            _, start, line, col = t.pragmas[0] if t.pragmas else (None, t.pos, t.line, t.col)
            text = " " * (col - 1) + source[start:toks[j].pos + len(end)]     # keeps error columns right
            chunks.append(_chunk(t.u, text, line))
            i = j + 1
        elif t.kind == "id" and t.u == "USES" and toks[i + 1].kind == "id":
            new, i = _uses(toks, i)
            chunks += new
        elif t.kind == "id" and t.u == "RECIPE" and toks[i + 1].kind == "id":
            k = i
            recipe, i = parse_recipe(source, toks, i)
            key = ("recipe", recipe.name.upper())
            if any(key in c.keys for c in chunks):
                raise STError(f"This cell has two recipes with the name {recipe.name}", t.line, t.col)
            text = source[t.pos:toks[i].pos + len("END_RECIPE")]
            begin = toks[k - 1].pos + len(toks[k - 1].text) if k else 0
            above = source[begin:t.pos]
            if k:                                    # what is behind the statement before belongs to that one
                above = above.partition("\n")[2]
            recipe.source = above.rpartition("\n\n")[2].strip() + "\n" * bool(above.strip()) + text
            chunks.append(Chunk(text, t.line, {key}, "RECIPE", recipe=recipe))
            i += 1
        elif t.kind == "id" and t.u == "NETWORK" and toks[i + 1].kind == "id":
            k = i
            net, i = parse_network(toks, i)
            key = ("network", net["name"].upper())
            if any(key in c.keys for c in chunks):
                raise STError(f"This cell has two networks with the name {net['name']}", t.line, t.col)
            text = source[toks[k].pos:toks[i - 1].pos + len("END_NETWORK")]
            chunks.append(Chunk(text, t.line, {key}, "NETWORK", network=net))
        else:
            cmd, i = _command(source, toks, i)
            commands.append(cmd)
    return chunks, commands


def _uses(toks, i):
    """USES FB_Motor V2, FB_Valve V1;   blocks from the user's library"""
    line, chunks = toks[i].line, []
    while True:
        name, version = toks[i + 1], toks[i + 2]
        if name.kind != "id" or name.u in RESERVED:
            raise STError("Expected the name of a library block, for example USES FB_Motor V2;", name.line, name.col)
        if version.kind != "id" or not re.fullmatch(r"V[1-9]\d{0,5}", version.u):
            raise STError(f"Say which version of {name.text} to use, for example USES {name.text} V1;",
                          version.line, version.col)
        chunks.append(Chunk("", line, {("uses", name.u)}, "USES", uses=(name.text, int(version.u[1:]))))
        i += 3
        if toks[i].text != ",":
            break
    if toks[i].text != ";":
        raise STError(f"Expected ';' but found '{toks[i].text}'", toks[i].line, toks[i].col)
    return chunks, i + 1


def _chunk(kind, text, line):
    try:
        if kind == "CONFIGURATION":
            cfg = parse_config(text)
            keys = {("var", v.name) for block, _ in cfg.globals for v in parse_st(block)["globals"]}
            return Chunk(text, line, {("config", "")} | keys, kind, config=cfg)
        unit = parse_st(text)
    except STError as e:
        raise STError(e.msg, e.line + line - 1, e.col, e.code) from None
    keys = {("pou", p.name) for p in unit["pous"]}
    keys |= {("type", e.name) for e in unit["enums"] + unit["types"]}
    keys |= {("type", i.name) for i in unit["interfaces"]}
    keys |= {("var", v.name) for v in unit["globals"]}
    return Chunk(text, line, keys, kind)


def _command(source, toks, i):
    t = toks[i]
    nxt = toks[i + 1]
    is_write = nxt.kind == "op" and nxt.text in (":=", ".", "[")
    if t.kind == "addr" or (t.kind == "id" and is_write):
        j = i
        while toks[j].text != ":=":
            if toks[j].kind == "eof" or toks[j].text == ";":
                raise STError("Expected ':=' and a value", t.line, t.col)
            j += 1
        k = j + 1
        while toks[k].kind != "eof" and toks[k].text != ";" and toks[k].line == toks[j].line:
            k += 1
        value = source[toks[j].pos + 2:toks[k - 1].pos + len(toks[k - 1].text)].strip()
        if k == j + 1:
            raise STError("Expected a value after ':='", toks[j].line, toks[j].col)
        return Command("WRITE", [source[t.pos:toks[j].pos].strip(), value], t.line), k
    if t.kind != "id" or t.u not in COMMANDS:
        raise STError(f"Unexpected '{t.text}'. A cell holds PROGRAM, FUNCTION_BLOCK, FUNCTION, INTERFACE, TYPE, "
                      f"VAR_GLOBAL, CONFIGURATION, NETWORK, RECIPE or USES, or online commands: {', '.join(COMMANDS)}, Variable := value;",
                      t.line, t.col)
    if t.u == "DASHBOARD":
        layout, j = parse_dashboard(toks, i)
        return Command("DASHBOARD", [layout], t.line), j
    j = i + 1
    while toks[j].kind != "eof" and toks[j].text != ";" and toks[j].line == t.line:
        j += 1
    rest = toks[i + 1:j]
    if t.u in ("SHOW", "TRACE"):
        text = source[rest[0].pos:rest[-1].pos + len(rest[-1].text)] if rest else ""
        args = [a.strip() for a in text.split(",")] if text else []
        if not all(args) and text:
            raise STError(f"{t.u} needs variable names separated by commas", t.line, t.col)
    elif t.u == "STEP":
        if len(rest) > 1 or (rest and (rest[0].kind != "int" or rest[0].val < 1)):
            raise STError("STEP takes a number of cycles, for example STEP 10;", t.line, t.col)
        args = [rest[0].val if rest else 1]
    elif t.u == "CAPTURE":
        if len(rest) > 1 or (rest and rest[0].kind != "id"):
            raise STError("CAPTURE takes one network name, for example CAPTURE Line;", t.line, t.col)
        args = [rest[0].text] if rest else []
    elif t.u == "CONNECT":
        if len(rest) > 1 or (rest and rest[0].kind != "id"):
            raise STError("CONNECT takes one PLC name, for example CONNECT Line1;", t.line, t.col)
        args = [rest[0].text] if rest else []
    elif t.u == "LOAD":
        version = re.fullmatch(r"V([1-9]\d{0,5})", rest[1].u) if len(rest) == 2 else None
        if not rest or rest[0].kind != "id" or len(rest) > 1 and not version:
            raise STError("LOAD takes a recipe, for example LOAD Shampoo_500ml; or LOAD Shampoo_500ml V2;", t.line, t.col)
        args = [rest[0].text, int(version[1]) if version else None]
    else:
        if rest:
            raise STError(f"{t.u} takes no arguments", rest[0].line, rest[0].col)
        args = []
    return Command(t.u, args, t.line), j


class Project:
    """All declarations of a notebook, in the order their cells were first run."""

    def __init__(self, default_name, library=None):
        self.default_name = default_name
        self.library = library          # blocks.UserLibrary
        self.chunks = []
        self.warnings = []              # of the last build: (label of the cell, text)

    def update(self, new, cell_id, label):
        """Replace what this cell declared before. Returns names taken over from other cells."""
        keys = set().union(*(c.keys for c in new)) if new else set()
        kept, at, replaced = [], None, set()
        for c in self.chunks:
            same = cell_id is not None and c.cell_id == cell_id
            if same or c.keys & keys:
                at = len(kept) if at is None else at
                if not same and cell_id is not None:
                    replaced |= c.keys & keys
            else:
                kept.append(c)
        for c in new:
            c.cell_id, c.label = cell_id, label
        at = len(kept) if at is None else at
        self.chunks = kept[:at] + new + kept[at:]
        return sorted(name or "CONFIGURATION" for _, name in replaced)

    @property
    def config(self):
        return next((c.config for c in self.chunks if c.config), None) or Config(self.default_name)

    def has_program(self):
        return any(c.kind == "PROGRAM" for c in self.chunks)

    @property
    def uses(self):
        """Library blocks this notebook asks for -> {name: version}"""
        return dict(c.uses for c in self.chunks if c.uses)

    def declared(self):
        return {n for c in self.chunks for kind, n in c.keys if kind in ("pou", "type")}

    @property
    def recipes(self):
        """Recipes in the cells of this notebook -> {upper-case name: Recipe}"""
        return {c.recipe.name.upper(): c.recipe for c in self.chunks if c.recipe}

    @property
    def networks(self):
        return [c.network for c in self.chunks if c.network]

    def library_blocks(self):
        return self.library.resolve(self.uses, self.declared()) if self.library and self.uses else []

    def _library_hint(self):
        """Library blocks that the notebook mentions without a USES."""
        if not self.library:
            return ""
        used = {t.u for c in self.chunks if c.kind not in ("CONFIGURATION", "RECIPE", "NETWORK") for t in lex(c.text) if t.kind == "id"}
        known = self.declared() | {n.upper() for n in self.uses}
        found = [f"{n} V{self.library.newest(n)}" for n in self.library.names() if n.upper() in used - known]
        return f"\nIn your library. Add this to a cell and run it:  USES {', '.join(found)};" if found else ""

    def assemble(self):
        """-> (source, origins); origins = [(first line, label, line in cell)]."""
        parts, origins, line = [], [], 1
        for c in self.chunks + self.library_blocks():
            for text, first in c.config.globals if c.config else ():
                parts.append(text)
                origins.append((line, c.label, c.line + first - 1))
                line += text.count("\n") + 1
            if c.kind in ("CONFIGURATION", "USES", "RECIPE", "NETWORK"):
                continue
            parts.append(c.text)
            origins.append((line, c.label, c.line))
            line += c.text.count("\n") + 1
        return "\n".join(parts) + "\n", origins

    def build(self):
        """Compile everything. -> (source, origins, config); raises CellError."""
        source, origins = self.assemble()
        cfg = self.config
        # Without a PROGRAM the declarations can still be checked, using an empty one.
        checked = source if self.has_program() else source + "PROGRAM PLC_PRG\nEND_PROGRAM\n"
        try:
            info = compile_st(checked)
            self.warnings = []
            for line, msg in info["warnings"]:
                label, cell_line = locate(origins, line)
                self.warnings.append((label, _format(line, 0, msg, checked).replace(f"line {line}:", f"line {cell_line}:", 1)))
        except STCompileError as e:
            msgs = []
            for line, col, _code, msg in e.errors:
                label, cell_line = locate(origins, line)
                text = _format(line, col, msg, source)
                msgs.append(text.replace(f"line {line}:", f"{label}, line {cell_line}:", 1) if label else msg)
            n = len(msgs)
            raise CellError(f"Build failed: {n} error{'s' if n > 1 else ''}\n" + "\n".join(msgs)
                            + self._library_hint()) from None
        if self.has_program():
            progs = info["programs"]
            if cfg.program is None:
                if len(progs) > 1 and "PLC_PRG" not in progs:
                    raise CellError("Several programs found. Add a CONFIGURATION that says which one the task runs.")
                cfg.program = info["main"]
            for program in [p for t in cfg.tasks for _, p in t.programs] or [cfg.program]:
                if program not in progs:
                    raise CellError(f"The CONFIGURATION runs PROGRAM {program}, but this notebook only has: "
                                    + ", ".join(progs))
            for t in cfg.tasks:
                var = info["globals"].get(t.single.upper()) if t.single else None
                if t.single and (var is None or var.type[1] != "BOOL"):
                    raise CellError(f"TASK {t.name}: SINGLE needs a BOOL variable from VAR_GLOBAL, not {t.single}")
        return source, origins, cfg


def locate(origins, line):
    """Line of the assembled source -> (cell label, line in that cell)."""
    hit = None
    for first, label, cell_line in origins:
        if first <= line:
            hit = (label, cell_line + line - first)
    return hit if hit and line else ("", 0)

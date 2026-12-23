"""Recipes: a recipe is a named set of values for variables of a PLC.

    RECIPE Shampoo_500ml
      Volume := 500.0;      // ml
      Settle := T#800ms;
    END_RECIPE
"""
import re
from dataclasses import dataclass

from .engine import STError, lex
from .engine.parser import RESERVED
from .layout import _Reader

MAX_ITEMS = 500
_BEHIND = re.compile(r"[ \t]*(?://([^\n]*)|\(\*([^\n]*?)\*\))")
_LITERALS = {"int", "real", "time", "str"}


@dataclass
class Item:
    path: str                       # Volume, SlotX[2] or drive.Limit
    value: str                      # as written, for example T#800ms
    text: str = ""                  # the comment behind it
    span: tuple = (0, 0)            # place of the value in the source


@dataclass
class Recipe:
    name: str
    items: list
    source: str = ""                 # RECIPE ... END_RECIPE, with the comments above it

    def writes(self):
        return [[i.path, i.value] for i in self.items]


def parse_recipe(source, toks, i):
    """toks[i] is RECIPE -> (Recipe, index of END_RECIPE)"""
    r = _Reader(toks, i)
    start, name = r.next(), r.next()
    if name.kind != "id" or name.u in RESERVED:
        r.fail("RECIPE needs a name, for example RECIPE Shampoo_500ml", name)
    items, seen = [], set()
    while r.t.u != "END_RECIPE":
        first = r.t
        if first.kind == "eof":
            r.fail("RECIPE has no END_RECIPE", start)
        if r.take(";"):
            continue
        if first.kind != "id" or first.u in RESERVED:
            r.fail("A RECIPE holds lines such as Volume := 500.0;")
        path = r.variable()
        if path.upper() in seen:
            r.fail(f"{path} is already in this recipe", first)
        seen.add(path.upper())
        r.expect(":=", " and a value")
        value = r.next()
        begin, last = value.pos, value
        if value.text == "-" and r.t.kind in ("int", "real"):
            last = r.next()
        elif value.kind == "id" and value.u not in RESERVED | {"END_RECIPE"}:
            while r.take("."):                       # E_Mode.Fast
                last = r.next()
        elif value.kind not in _LITERALS:
            r.fail(f"{path} needs a value, for example 500.0, TRUE, T#2s or 'text'", value)
        if r.t.text != ";":
            r.fail("A recipe holds only fixed values. Expected ';'")
        end = r.next()
        comment = _BEHIND.match(source, end.pos + 1)
        stop = last.pos + len(last.text)
        items.append(Item(path, source[begin:stop], ((comment[1] or comment[2] or "").strip() if comment else ""),
                          (begin, stop)))
    if not items:
        r.fail(f"The RECIPE {name.text} is empty", start)
    if len(items) > MAX_ITEMS:
        r.fail(f"A RECIPE holds at most {MAX_ITEMS} values", start)
    return Recipe(name.text, items), r.i


def read_recipe(source):
    """The only recipe in source. Raises STError."""
    toks = lex(source)
    if toks[0].u != "RECIPE" or toks[1].kind != "id":
        raise STError("Expected RECIPE and a name", toks[0].line, toks[0].col)
    recipe, end = parse_recipe(source, toks, 0)
    if toks[end + 1].kind != "eof":
        raise STError("There is something behind END_RECIPE", toks[end + 1].line, toks[end + 1].col)
    return recipe


def with_values(source, values):
    """source with new values: {upper-case path: text}. Everything else stays, also the comments."""
    for item in reversed(read_recipe(source).items):
        new = values.get(item.path.upper())
        if new is not None:
            source = source[:item.span[0]] + new + source[item.span[1]:]
    return source


def with_name(source, new):
    name = lex(source)[1]                            # only here: a variable may have the same name
    return source[:name.pos] + new + source[name.pos + len(name.text):]


def recipe_text(name, values):
    """values: [(path, text)]"""
    wide = max(len(p) for p, _ in values)
    return "\n".join([f"RECIPE {name}", *(f"  {p:<{wide}} := {v};" for p, v in values), "END_RECIPE"])


def meaning(value):
    """Equal for texts that mean the same, such as 200.0 and 200.00."""
    return tuple(t.val if t.kind in _LITERALS else t.u for t in lex(value))

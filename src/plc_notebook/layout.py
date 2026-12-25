"""The DASHBOARD language: which elements an operator interface has, and how a cell describes them."""
import re
from dataclasses import dataclass, field

from .engine import STError

_COLORS = ("GREEN", "RED", "YELLOW", "BLUE", "GRAY")
_SCALE = {"MIN": "number", "MAX": "number", "UNIT": "text"}
_COMMON = {"ENABLE": "variable"}


@dataclass(frozen=True)
class Kind:
    example: str
    options: dict
    needs: str                                       # what the variables have to be
    most: int = 1                                    # number of variables


KINDS = {
    "BUTTON": Kind("BUTTON 'Start' : i_bStartBtn;", {"COLOR": "color", **_COMMON}, "BOOL"),
    "SWITCH": Kind("SWITCH 'Power' : i_bPowerOn;", _COMMON, "BOOL"),
    "LAMP": Kind("LAMP 'Ready' : s_bReady (COLOR := GREEN);", {"COLOR": "color"}, "BOOL"),
    "VALUE": Kind("VALUE 'Position' : s_fbAxisX.ActualPosition (UNIT := 'mm');", {"UNIT": "text", "DECIMALS": "number"}, "value"),
    "INPUT": Kind("INPUT 'Velocity' : i_fSpeed (MIN := 0, MAX := 500);", {**_SCALE, **_COMMON}, "value"),
    "SLIDER": Kind("SLIDER 'Override' : i_fPercent (MIN := 0, MAX := 100);", {**_SCALE, **_COMMON}, "number"),
    "AXES": Kind("AXES 'Machine' : s_fbAxis1, s_fbAxis2 (MIN := 0, MAX := 500);",
                 {**_SCALE, "TARGET": "signal", "HOME": "signal", "POINTS": "points"}, "AXIS_REF", 4),
    "STATES": Kind("STATES 'Master' : s_fbAxis1;", {}, "AXIS_REF"),
    "TREND": Kind("TREND 'Velocity' : s_fbAxis1.ActualVelocity, s_fbAxis2.ActualVelocity (SECONDS := 10);",
                  {**_SCALE, "SECONDS": "number"}, "number", 3),
    "MOTOR": Kind("MOTOR 'Drive' : q_bMotor (SPEED := s_fSpeed, MAX := 100, UNIT := '%');",
                  {"SPEED": "signal", "MAX": "number", "UNIT": "text"}, "motor"),
    "CONVEYOR": Kind("CONVEYOR 'Line' : q_bMotor (POSITION := s_fBottle, COUNT := s_nBottles, MAX := 6);",
                     {"POSITION": "signal", "COUNT": "signal", "MAX": "number"}, "BOOL"),
    "RECIPES": Kind("RECIPES 'Product' : Shampoo_500ml, Soap_250ml V2 (ENABLE := s_bStopped, EDIT := i_bEditMode);", {**_COMMON, "EDIT": "variable"}, "recipe", 12),
    "MIXER": Kind("MIXER 'Plant' : q_bWaterValve, q_bSoapValve (LEVEL := s_fLevel, MAX := 1000, UNIT := 'kg', LABELS := 'Water, Soap', "
                  "AGITATOR := s_fSpeed, TEMPERATURE := s_fTemp, HEATER := q_bHeating, COOLER := q_bCooling, DRAIN := q_bDrain);",
                  {"LEVEL": "signal", "MAX": "number", "UNIT": "text", "LABELS": "text", "AGITATOR": "signal", "TEMPERATURE": "signal",
                   "HEATER": "variable", "COOLER": "variable", "DRAIN": "variable"}, "BOOL", 5),
    "ENERGY": Kind("ENERGY : s_fSolar, s_fGrid, s_fBattery, s_fHouse (LEVEL := s_fCharge, MAX := 10, UNIT := 'kW');",
                   {"LEVEL": "signal", "MAX": "number", "UNIT": "text", "LABELS": "text", "FAILED": "variable"}, "number", 4),
    "COOLING": Kind("COOLING : s_fPump1, s_fPump2 (CHIP := s_fChip, COLD := s_fCold, WARM := s_fWarm, FLOW := s_fFlow, MAX := 1600, HOT := 80, "
                    "FAN := s_fFan, LOAD := i_fLoad, FAULT1 := s_bFault1, FAULT2 := s_bFault2);",
                    {"CHIP": "signal", "COLD": "signal", "WARM": "signal", "FLOW": "signal", "MAX": "number", "HOT": "number",
                     "FAN": "signal", "LOAD": "signal", "FAULT1": "variable", "FAULT2": "variable"}, "number", 2),
    "PICKPLACE": Kind("PICKPLACE : s_fbAxisX, s_fbAxisZ (MIN := 0, MAX := 600, DEPTH := 120, SIZE := 40, PICK := s_fPickX, BOXX := s_aSlotX, "
                      "BOXZ := s_aSlotZ, GRIPPER := q_bGripper, HELD := s_bHolding, FEED := s_fFeed, COUNT := s_nInBox);",
                      {**_SCALE, "DEPTH": "number", "SIZE": "number", "PICK": "signal", "BOXX": "points", "BOXZ": "points",
                       "GRIPPER": "variable", "HELD": "variable", "FEED": "signal", "COUNT": "signal"}, "AXIS_REF", 2),
}
_REQUIRED = {"SLIDER": ("MIN", "MAX"), "AXES": ("MIN", "MAX"), "MIXER": ("LEVEL", "MAX"), "ENERGY": ("LEVEL",), "COOLING": ("CHIP", "COLD", "WARM", "FLOW", "MAX"),
             "PICKPLACE": ("MIN", "MAX", "DEPTH", "SIZE", "PICK", "BOXX", "BOXZ", "GRIPPER", "HELD", "COUNT")}
MEMBERS = {
    "AXES": ("ActualPosition", "State", "SoftLimitEnable", "SoftLimitNegative", "SoftLimitPositive"),
    "PICKPLACE": ("ActualPosition", "State"),
    "STATES": ("State", "AxisErrorID", "ErrorText"),
}


@dataclass
class Layout:
    title: str
    plc: str | None
    groups: list = field(default_factory=list)       # [{"title", "elements": [element, ...]}]

    @property
    def elements(self):
        return [e for g in self.groups for e in g["elements"]]


class _Reader:
    def __init__(self, toks, i):
        self.toks, self.i = toks, i

    @property
    def t(self):
        return self.toks[self.i]

    def next(self):
        self.i += 1
        return self.toks[self.i - 1]

    def take(self, text):
        if self.t.u == text and self.t.kind in ("op", "id"):
            return self.next()
        return None

    def expect(self, text, hint=""):
        return self.take(text) or self.fail(f"Expected '{text}'{hint}")

    def fail(self, message, tok=None):
        tok = tok or self.t
        raise STError(message, tok.line, tok.col)

    def text(self):
        return self.next().val if self.t.kind == "str" else ""

    def variable(self):
        """X1.ActualPosition or buffer[2]"""
        if self.t.kind != "id":
            self.fail("Expected a variable name")
        path = self.next().text
        while True:
            if self.take("."):
                if self.t.kind != "id":
                    self.fail("Expected a name after '.'")
                path += "." + self.next().text
            elif self.take("["):
                minus = "-" if self.take("-") else ""
                if self.t.kind != "int":
                    self.fail("Expected a number as array index")
                path += f"[{minus}{self.next().val}]"
                self.expect("]")
            else:
                return path

    def option(self, name, kind):
        if kind == "text":
            return self.next().val if self.t.kind == "str" else self.fail(f"{name} needs a text, for example 'mm'")
        if kind in ("variable", "signal", "points"): # a BOOL, a number, an array of numbers
            return self.variable()
        if kind == "color":
            if self.t.u not in _COLORS:
                self.fail(f"{name} is one of {', '.join(_COLORS)}")
            return self.next().u.lower()
        sign = -1 if self.take("-") else 1
        if self.t.kind not in ("int", "real"):
            self.fail(f"{name} needs a number")
        return sign * self.next().val


def parse_dashboard(toks, i):
    """toks[i] is DASHBOARD -> (Layout, index after END_DASHBOARD)"""
    r = _Reader(toks, i)
    start = r.next()
    layout = Layout(r.text(), None)
    if r.take("ON"):
        if r.t.kind != "id":
            r.fail("ON needs the name of a PLC, for example DASHBOARD 'Line' ON Line1")
        layout.plc = r.next().text
    group = None                                     # the open GROUP
    while not r.take("END_DASHBOARD"):
        t = r.t
        if t.kind == "eof":
            r.fail("DASHBOARD has no END_DASHBOARD", start)
        elif r.take(";"):
            continue
        elif r.take("GROUP"):
            if group:
                r.fail("The GROUP before has no END_GROUP", t)
            group = {"title": r.text(), "elements": []}
            layout.groups.append(group)
        elif r.take("END_GROUP"):
            if not group:
                r.fail("END_GROUP without GROUP", t)
            group = None
        elif t.kind == "id" and t.u in KINDS:
            if group:
                group["elements"].append(_element(r))
            else:                                    # elements outside a GROUP share an untitled one
                if not layout.groups or not layout.groups[-1].get("loose"):
                    layout.groups.append({"title": "", "elements": [], "loose": True})
                layout.groups[-1]["elements"].append(_element(r))
        else:
            r.fail(f"Unexpected '{t.text}'. A DASHBOARD holds GROUP, {', '.join(KINDS)}")
    if group:
        r.fail("GROUP has no END_GROUP", toks[r.i - 1])
    if not layout.elements:
        r.fail("The DASHBOARD is empty", start)
    return layout, r.i


def _element(r):
    word = r.next()
    kind = KINDS[word.u]
    e = {"kind": word.u, "line": word.line, "text": r.text(), "options": {}}
    r.expect(":", f" and a variable, for example {kind.example}")
    e["names"], e["versions"] = [], []
    while True:
        e["names"].append(r.variable())
        version = kind.needs == "recipe" and re.fullmatch(r"V([1-9]\d{0,5})", r.t.u)
        e["versions"].append(int(version[1]) if version else None)
        if version:
            r.next()
        if not r.take(","):
            break
    if len(e["names"]) > kind.most:
        what = "recipe" if kind.needs == "recipe" else "variable"
        r.fail(f"{word.u} takes {f'one {what}' if kind.most == 1 else f'at most {kind.most} {what}s'}", word)
    if r.take("("):
        while True:
            name = r.next()
            if name.u not in kind.options:
                r.fail(f"{word.u} has no option {name.text}. Options: {', '.join(kind.options) or 'none'}", name)
            r.expect(":=")
            e["options"][name.u.lower()] = r.option(name.u, kind.options[name.u])
            if not r.take(","):
                break
        r.expect(")")
    r.expect(";")
    o = e["options"]
    for name in _REQUIRED.get(word.u, ()):
        if name.lower() not in o:
            r.fail(f"{word.u} needs {name}, for example {kind.example}", word)
    if "min" in o and "max" in o and o["min"] >= o["max"]:
        r.fail("MIN must be smaller than MAX", word)
    if word.u in ("MOTOR", "CONVEYOR", "MIXER", "ENERGY", "COOLING") and o.get("max", 1) <= 0:
        r.fail("MAX must be greater than 0", word)
    if word.u == "RECIPES" and "edit" in o and any(e["versions"]):
        r.fail("With EDIT, the dashboard shows the newest version of every recipe. Leave out the version", word)
    if word.u == "MIXER":
        labels = [x.strip() for x in o.pop("labels", ",".join(e["names"])).split(",")]
        if len(labels) != len(e["names"]):
            r.fail(f"LABELS needs one text for each valve, for example {kind.example}", word)
        o["labels"] = labels
    if word.u == "ENERGY" and "labels" in o:
        o["labels"] = [x.strip() for x in o["labels"].split(",")]
        if len(o["labels"]) != 4 or not all(o["labels"]):
            r.fail("LABELS of ENERGY needs four texts, for example LABELS := 'Generator, Grid, Battery, Computers'", word)
    if word.u == "COOLING" and len(e["names"]) != 2:
        r.fail(f"COOLING needs the speeds of two pumps, for example {kind.example}", word)
    if word.u == "ENERGY" and len(e["names"]) != 4:
        r.fail(f"ENERGY needs four powers: solar, grid, battery and house, for example {kind.example}", word)
    if word.u == "PICKPLACE":
        if len(e["names"]) != 2:
            r.fail("PICKPLACE needs two axes: the one to the side, then the one up and down", word)
        if o["depth"] <= 0 or o["size"] <= 0:
            r.fail("DEPTH and SIZE must be greater than 0", word)
    if "count" in o and "max" not in o:
        r.fail(f"COUNT needs MAX, the number that fills the box, for example {kind.example}", word)
    if word.u == "AXES" and len(e["names"]) > 1 and o.keys() & {"target", "home", "points"}:
        r.fail("TARGET, HOME and POINTS need an AXES element with only one axis", word)
    if o.get("seconds", 1) <= 0:
        r.fail("SECONDS must be greater than 0", word)
    if not 0 <= o.get("decimals", 0) <= 9 or o.get("decimals", 0) % 1:
        r.fail("DECIMALS is a whole number from 0 to 9", word)
    e["text"] = e["text"] or ("" if word.u in ("AXES", "TREND", "CONVEYOR", "PICKPLACE", "MIXER", "ENERGY", "COOLING") else "Recipe" if word.u == "RECIPES" else e["names"][0])
    return e

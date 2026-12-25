"""Data types, arithmetic helpers, built-in functions and standard function blocks."""
import datetime
import math
import re
import struct

# ════════════════════════════════════════════════════════════════════════════
#  Runtime library: IEC data types, arithmetic helpers, built-in functions,
#  and the standard function blocks (TON, TOF, TP, CTU, CTD, CTUD, R_TRIG, ...)
# ════════════════════════════════════════════════════════════════════════════
class PLCFault(Exception):
    """A runtime exception that stops the PLC (like a CODESYS exception / watchdog)."""


PRIM_INT = {"SINT": (-2**7, 2**7 - 1), "INT": (-2**15, 2**15 - 1), "DINT": (-2**31, 2**31 - 1),
            "LINT": (-2**63, 2**63 - 1), "USINT": (0, 2**8 - 1), "UINT": (0, 2**16 - 1),
            "UDINT": (0, 2**32 - 1), "ULINT": (0, 2**64 - 1), "BYTE": (0, 2**8 - 1),
            "WORD": (0, 2**16 - 1), "DWORD": (0, 2**32 - 1), "LWORD": (0, 2**64 - 1)}
PRIM_ALL = set(PRIM_INT) | {"BOOL", "REAL", "LREAL", "TIME", "LTIME", "STRING",
                            "DATE", "TOD", "DT"}


class RT:
    """Run-time state shared by every object of one virtual PLC."""
    def __init__(self, max_loops=2_000_000):
        self.now = 0              # simulated time since power-on [ms]
        self.scan_count = 0
        self.io = {}              # process image:  '%IX0.0' -> value
        self.loops = 0
        self.max_loops = max_loops
        self.axes, self.cams, self.motion_time = [], [], 0      # see motion.py

    def wd(self):                 # called inside WHILE / REPEAT: poor-man's watchdog
        self.loops += 1
        if self.loops > self.max_loops:
            raise PLCFault(f"Watchdog: more than {self.max_loops:,} loop iterations in one scan (endless loop?)")


class Globals:
    """Holder object for VAR_GLOBAL."""


# ── scalar helpers ──────────────────────────────────────────────────────────
_pk32 = struct.Struct("f")


def _f32(x):
    """Round to IEEE-754 single precision (what a PLC REAL really is)."""
    try:
        return _pk32.unpack(_pk32.pack(x))[0]
    except OverflowError:
        return math.inf if x > 0 else -math.inf


def _round(x):
    """REAL -> integer, round half away from zero."""
    if x != x or x in (math.inf, -math.inf):
        return 0
    return int(math.floor(abs(x) + 0.5)) * (1 if x >= 0 else -1)


def _make_int_cv(lo, hi):
    span = hi - lo + 1
    def cv(x):
        if x.__class__ is not int:
            x = _round(x) if isinstance(x, float) else int(x)
        if lo <= x <= hi:
            return x
        return (x - lo) % span + lo            # two's-complement wrap-around
    return cv


for _n, (_lo, _hi) in PRIM_INT.items():
    globals()[f"_cv_{_n}"] = _make_int_cv(_lo, _hi)


def _cv_TIME(x):
    return _round(x) if isinstance(x, float) else int(x)


def _idiv(a, b):
    if b == 0:
        raise PLCFault("Division by zero")
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _fdiv(a, b):
    try:
        return a / b
    except ZeroDivisionError:                 # REAL / 0 -> +-INF / NaN, no exception
        return math.nan if a == 0 or a != a else math.copysign(math.inf, a) * math.copysign(1, b)


def _div(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return _fdiv(a, b)
    return _idiv(a, b)


def _mod(a, b):
    return 0 if b == 0 else a - b * _idiv(a, b)


def _pow(a, b):
    try:
        return math.pow(a, b)
    except OverflowError:
        return math.inf
    except (ValueError, ZeroDivisionError):
        return math.nan


def _and(a, b): return (a and b) if isinstance(a, bool) and isinstance(b, bool) else (a & b)
def _or(a, b):  return (a or b) if isinstance(a, bool) and isinstance(b, bool) else (a | b)
def _xor(a, b): return (a != b) if isinstance(a, bool) and isinstance(b, bool) else (a ^ b)
def _not(a):    return (not a) if isinstance(a, bool) else ~a


def _range(a, b, s=1):
    if s == 0:
        raise PLCFault("FOR loop with BY 0")
    a, b, s = int(a), int(b), int(s)
    return range(a, b + 1, s) if s > 0 else range(a, b - 1, s)


class PLCArray:
    """ARRAY[lo..hi] OF T with run-time bounds checking."""
    __slots__ = ("lo", "hi", "a", "et")

    def __init__(self, lo, hi, items, et, dflt):
        self.lo, self.hi, self.et = lo, hi, et
        n = hi - lo + 1
        items = list(items)[:n]
        self.a = items + [dflt() for _ in range(n - len(items))]

    def __getitem__(self, i):
        if i < self.lo or i > self.hi:
            raise PLCFault(f"Array index {i} out of range [{self.lo}..{self.hi}]")
        return self.a[i - self.lo]

    def __setitem__(self, i, v):
        if i < self.lo or i > self.hi:
            raise PLCFault(f"Array index {i} out of range [{self.lo}..{self.hi}]")
        self.a[i - self.lo] = v

    def __len__(self):
        return len(self.a)

    def __iter__(self):
        return iter(self.a)

    def copy(self):
        c = PLCArray.__new__(PLCArray)
        c.lo, c.hi, c.et = self.lo, self.hi, self.et
        c.a = [x.copy() for x in self.a] if isinstance(self.a[0], (PLCArray, _Struct)) else list(self.a)
        return c

    def assign(self, other):
        """Whole array := array. The object stays the same, because others may refer to it."""
        if len(other.a) != len(self.a):
            raise PLCFault(f"An array with {len(other.a)} elements does not fit into one with {len(self.a)}")
        if other is not self:
            self.a[:] = other.copy().a

    @property
    def me(self):                              # so that m[1, 2] can be reached as attribute + index
        return self


class _Struct:
    """Base class of every STRUCT. The generated classes set _fields, _types and _names."""
    _fields, _types, _names = (), {}, {}

    def init(self, **values):
        for k, v in values.items():
            setattr(self, k, v)
        return self

    def copy(self):
        c = object.__new__(type(self))
        for k, v in self.__dict__.items():
            c.__dict__[k] = v.copy() if isinstance(v, (PLCArray, _Struct)) else v
        return c

    def assign(self, other):
        for k, v in other.__dict__.items():
            if isinstance(v, (PLCArray, _Struct)):
                self.__dict__[k].assign(v)
            else:
                self.__dict__[k] = v


def plain(v):
    """Lists and dictionaries instead of arrays and structures: keeps RETAIN values over a change of the program."""
    if isinstance(v, PLCArray):
        return [plain(x) for x in v.a]
    return {k: plain(x) for k, x in v.__dict__.items()} if isinstance(v, _Struct) else v


def refill(v, old):
    """The new value for a variable that is v now and had the plain() value old."""
    if isinstance(v, PLCArray) and isinstance(old, list):
        v.a[:len(old)] = [refill(x, o) for x, o in zip(v.a, old)]
        return v
    if isinstance(v, _Struct) and isinstance(old, dict):
        for k, o in old.items():
            if k in v.__dict__:
                setattr(v, k, refill(getattr(v, k), o))
        return v
    return old if type(old) is type(v) else v


# ── formatting ──────────────────────────────────────────────────────────────
def fmt_time(ms):
    ms = int(ms)
    if ms == 0:
        return "T#0ms"
    sign, ms = ("-" if ms < 0 else ""), abs(ms)
    parts = []
    for unit, size in (("d", 86_400_000), ("h", 3_600_000), ("m", 60_000), ("s", 1000), ("ms", 1)):
        q, ms = divmod(ms, size)
        if q:
            parts.append(f"{q}{unit}")
    return "T#" + sign + "".join(parts)


def fmt_date(ts, ms):
    day = datetime.date(1970, 1, 1) + datetime.timedelta(days=min(max(ms // 86_400_000, 0), 2_900_000))
    rest = ms % 86_400_000
    clock = f"{rest // 3_600_000:02}:{rest // 60_000 % 60:02}:{rest // 1000 % 60:02}"
    clock += f".{rest % 1000:03}" if rest % 1000 else ""
    return f"D#{day}" if ts == "DATE" else f"TOD#{clock}" if ts == "TOD" else f"DT#{day}-{clock}"


def fmt_value(v, ts="", enums=None):
    """Format a value the way an online-monitor would show it."""
    if ts.startswith("ITF:"):
        return f"<{type(v).__name__[3:]}>" if v is not None else "<not assigned>"
    if ts == "BOOL" or isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if ts in ("TIME", "LTIME"):
        return fmt_time(v)
    if ts in ("DATE", "TOD", "DT"):
        return fmt_date(ts, v)
    if ts == "REAL":
        return f"{v:.7g}"
    if ts == "LREAL" or isinstance(v, float):
        return f"{v:.15g}"
    if ts.startswith("ENUM:"):
        name = (enums or {}).get(ts[5:], {}).get(v)
        return f"{name} ({v})" if name else str(v)
    if isinstance(v, str):
        return repr(v)
    if isinstance(v, PLCArray):
        return "[" + ", ".join(fmt_value(x, v.et, enums) for x in v.a) + "]"
    if isinstance(v, _Struct):
        return "(" + ", ".join(f"{v._names[f]} := {fmt_value(getattr(v, f), v._types[f], enums)}" for f in v._fields) + ")"
    if isinstance(v, _FB):
        return f"<{type(v).__name__.removeprefix('FB_')}>"
    return str(v)


def _number(text):
    """The number at the beginning of a text, as in CODESYS: '12 kg' is 12, a text without a number is 0."""
    m = re.match(r"\s*([+-]?\d+)(\.\d*)?([eE][+-]?\d+)?", text)
    return 0 if not m else float(m[0]) if m[2] or m[3] else int(m[1])


# ── type conversion  (X_TO_Y, TO_Y) ─────────────────────────────────────────
def _conv(src, tgt, x):
    if src in ("DATE", "DT") and tgt in PRIM_INT and src != tgt:
        x //= 1000                                    # seconds since 1970-01-01, as in CODESYS
    if tgt in ("DATE", "TOD", "DT"):
        if isinstance(x, str):
            raise PLCFault(f"Unsupported conversion {src}_TO_{tgt}")
        if src in PRIM_INT and tgt != "TOD":
            return int(x) * 1000 // (86_400_000 if tgt == "DATE" else 1) * (86_400_000 if tgt == "DATE" else 1)
        x = int(x)
        return x - x % 86_400_000 if tgt == "DATE" else x % 86_400_000 if tgt == "TOD" else x
    if isinstance(x, str) and (tgt in PRIM_INT or tgt in ("REAL", "LREAL")):
        x = _number(x)
    if tgt in PRIM_INT:
        return globals()[f"_cv_{tgt}"](x)
    if tgt in ("REAL", "LREAL"):
        return _f32(float(x)) if tgt == "REAL" else float(x)
    if tgt == "BOOL":
        return x.strip().upper() in ("TRUE", "1") if isinstance(x, str) else bool(x)
    if tgt in ("TIME", "LTIME"):
        return _cv_TIME(x)
    if tgt == "STRING":
        if isinstance(x, bool):
            return "TRUE" if x else "FALSE"
        if src in ("TIME", "LTIME"):
            return fmt_time(x)
        if src in ("DATE", "TOD", "DT"):
            return fmt_date(src, x)
        if isinstance(x, float):
            return f"{x:.7g}" if src == "REAL" else f"{x:.15g}"
        return str(x)
    raise PLCFault(f"Unsupported conversion {src}_TO_{tgt}")


def _to_bcd(x):
    if x < 0:
        raise PLCFault("A negative number has no BCD value")
    return int(str(x), 16)


def _from_bcd(x):
    text = f"{x:x}"
    if not text.isdecimal():
        raise PLCFault(f"16#{text.upper()} is not a BCD value")
    return int(text)


# ── built-in functions (_bf_NAME) ───────────────────────────────────────────
def _bf_ABS(x): return abs(x)
def _bf_SQRT(x): return math.sqrt(x) if x >= 0 else math.nan
def _bf_LN(x): return math.log(x) if x > 0 else (-math.inf if x == 0 else math.nan)
def _bf_LOG(x): return math.log10(x) if x > 0 else (-math.inf if x == 0 else math.nan)
def _bf_EXP(x):
    try: return math.exp(x)
    except OverflowError: return math.inf
def _bf_SIN(x): return math.sin(x)
def _bf_COS(x): return math.cos(x)
def _bf_TAN(x): return math.tan(x)
def _bf_ASIN(x): return math.asin(x) if -1 <= x <= 1 else math.nan
def _bf_ACOS(x): return math.acos(x) if -1 <= x <= 1 else math.nan
def _bf_ATAN(x): return math.atan(x)
def _bf_ATAN2(y, x): return math.atan2(y, x)
def _bf_EXPT(a, b): return _pow(a, b)
def _bf_MIN(*a): return min(a)
def _bf_MAX(*a): return max(a)
def _bf_LIMIT(mn, x, mx):                             # MIN(MAX(IN, MN), MX), also if MN > MX
    x = mn if x < mn else x
    return mx if x > mx else x
def _bf_SEL(g, a, b): return b if g else a
def _bf_MUX(k, *a):
    if not 0 <= k < len(a):
        raise PLCFault(f"MUX selector {k} out of range")
    return a[k]
def _bf_TRUNC(x): return int(x) if x == x and abs(x) != math.inf else 0
def _bf_FLOOR(x): return math.floor(x)
def _bf_CEIL(x): return math.ceil(x)
def _bf_SHL(x, n, mask=None): return _shift(x << _count(n), mask)
def _bf_SHR(x, n, mask=None): return _shift(x, mask) >> _count(n)
def _bf_ROL(x, n, mask):
    bits = mask.bit_length()
    n, x = n % bits, x & mask
    return (x << n | x >> bits - n) & mask
def _bf_ROR(x, n, mask): return _bf_ROL(x, -n, mask)
def _shift(x, mask): return x if mask is None else x & mask
def _count(n):
    if n < 0:
        raise PLCFault("The number of places to shift is negative")
    return min(n, 64)
def _bf_MOVE(x): return x
def _bf_LEN(s): return len(s)
def _bf_CONCAT(*a): return "".join(a)
def _bf_LEFT(s, n): return s[:max(n, 0)]
def _bf_RIGHT(s, n): return s[len(s) - n:] if n > 0 else ""
def _bf_MID(s, n, p): return s[max(p, 1) - 1: max(p, 1) - 1 + max(n, 0)]
def _bf_FIND(s1, s2): return s1.find(s2) + 1 if s2 else 0
def _bf_INSERT(s1, s2, p): return s1[:max(p, 0)] + s2 + s1[max(p, 0):]
def _bf_DELETE(s, n, p): return s[:max(p, 1) - 1] + s[max(p, 1) - 1 + max(n, 0):]
def _bf_REPLACE(s1, s2, n, p): return s1[:max(p, 1) - 1] + s2 + s1[max(p, 1) - 1 + max(n, 0):]
def _bf_CONCAT_DATE_TOD(d, t): return d + t


# name -> kind of result: 'real' | 'int' | 'str' | 'time' | 'promote' (numeric promotion of args) | 'same'
BUILTINS = {"ABS": "same", "SQRT": "real", "LN": "real", "LOG": "real", "EXP": "real", "SIN": "real",
            "COS": "real", "TAN": "real", "ASIN": "real", "ACOS": "real", "ATAN": "real", "ATAN2": "real",
            "EXPT": "real", "MIN": "promote", "MAX": "promote", "LIMIT": "promote", "SEL": "promote1",
            "MUX": "promote1", "TRUNC": "int", "FLOOR": "int", "CEIL": "int", "SHL": "same", "SHR": "same",
            "ROL": "same", "ROR": "same", "MOVE": "same",
            "LEN": "int", "CONCAT": "str", "LEFT": "str", "RIGHT": "str", "MID": "str", "FIND": "int",
            "INSERT": "str", "DELETE": "str", "REPLACE": "str", "CONCAT_DATE_TOD": "dt",
            "TIME": "time"}
# Operators that can also be written as functions: ADD(a, b, c)
OPERATORS = {"ADD": "+", "MUL": "*", "SUB": "-", "DIV": "/", "MOD": "MOD", "AND": "AND", "OR": "OR", "XOR": "XOR",
             "GT": ">", "GE": ">=", "EQ": "=", "LE": "<=", "LT": "<", "NE": "<>"}
BUILTINS |= {n: "operator" for n in OPERATORS}
# Names of the inputs; "IN1..." stands for any number of inputs IN1, IN2, IN3.
_ONE, _TWO, _MANY = ("IN",), ("IN1", "IN2"), ("IN1...",)
PARAMETERS = {n: _ONE for n in BUILTINS} | {n: _MANY for n in ("MIN", "MAX", "CONCAT", *OPERATORS)}
PARAMETERS |= {n: _TWO for n in ("SUB", "DIV", "MOD", "NE", "EXPT", "FIND")} | {n: ("IN", "N") for n in ("SHL", "SHR", "ROL", "ROR")}
PARAMETERS |= {"TIME": (), "ATAN2": ("Y", "X"), "LIMIT": ("MN", "IN", "MX"), "SEL": ("G", "IN0", "IN1"), "MUX": ("K", "IN0..."),
               "LEFT": ("IN", "L"), "RIGHT": ("IN", "L"), "MID": ("IN", "L", "P"), "INSERT": ("IN1", "IN2", "P"),
               "DELETE": ("IN", "L", "P"), "REPLACE": ("IN1", "IN2", "L", "P"), "CONCAT_DATE_TOD": ("IN1", "IN2")}


# ════════════════════════════════════════════════════════════════════════════
#  Standard function blocks
# ════════════════════════════════════════════════════════════════════════════
STD_FBS = {
    "TON":    dict(inputs=[("IN", "BOOL"), ("PT", "TIME")], outputs=[("Q", "BOOL"), ("ET", "TIME")]),
    "TOF":    dict(inputs=[("IN", "BOOL"), ("PT", "TIME")], outputs=[("Q", "BOOL"), ("ET", "TIME")]),
    "TP":     dict(inputs=[("IN", "BOOL"), ("PT", "TIME")], outputs=[("Q", "BOOL"), ("ET", "TIME")]),
    "CTU":    dict(inputs=[("CU", "BOOL"), ("RESET", "BOOL"), ("PV", "INT")], outputs=[("Q", "BOOL"), ("CV", "INT")]),
    "CTD":    dict(inputs=[("CD", "BOOL"), ("LOAD", "BOOL"), ("PV", "INT")], outputs=[("Q", "BOOL"), ("CV", "INT")]),
    "CTUD":   dict(inputs=[("CU", "BOOL"), ("CD", "BOOL"), ("RESET", "BOOL"), ("LOAD", "BOOL"), ("PV", "INT")],
                   outputs=[("QU", "BOOL"), ("QD", "BOOL"), ("CV", "INT")]),
    "R_TRIG": dict(inputs=[("CLK", "BOOL")], outputs=[("Q", "BOOL")]),
    "F_TRIG": dict(inputs=[("CLK", "BOOL")], outputs=[("Q", "BOOL")]),
    "RS":     dict(inputs=[("SET", "BOOL"), ("RESET1", "BOOL")], outputs=[("Q1", "BOOL")]),
    "SR":     dict(inputs=[("SET1", "BOOL"), ("RESET", "BOOL")], outputs=[("Q1", "BOOL")]),
    "BLINK":  dict(inputs=[("ENABLE", "BOOL"), ("TIMELOW", "TIME"), ("TIMEHIGH", "TIME")], outputs=[("OUT", "BOOL")]),
}


# Counters for other types: CTU_DINT counts like CTU, but with DINT
TYPED_COUNTERS = {f"{c}_{t}": (c, t) for c in ("CTU", "CTD", "CTUD") for t in ("DINT", "LINT", "UDINT", "ULINT")}
STD_FBS |= {n: {k: [(p, t if p in ("PV", "CV") else pt) for p, pt in STD_FBS[c][k]] for k in ("inputs", "outputs")}
            for n, (c, t) in TYPED_COUNTERS.items()}


# Pin names of the standard that differ from those of CODESYS: both can be used.
PIN_ALIASES = {"CTU": {"R": "RESET"}, "CTD": {"LD": "LOAD"}, "CTUD": {"R": "RESET", "LD": "LOAD"},
               "SR": {"S1": "SET1", "R": "RESET"}, "RS": {"S": "SET", "R1": "RESET1"}}
PIN_ALIASES |= {n: PIN_ALIASES[c] for n, (c, _) in TYPED_COUNTERS.items()}


WHOLE = ("FB:", "ITF:", "ARRAY", "ST:")          # type strings of variables that have no single value


def pyname(u):
    return "v_" + u.lower()


def _itf(obj, name):
    """The block behind an interface variable, before a member is used."""
    if obj is None:
        raise PLCFault(f"Interface '{name}' is not assigned to a function block")
    return obj


class _FB:
    """Base class of every function block and program instance."""
    _inputs, _outputs, _types, _names = (), (), {}, {}

    def call(self, *args, **kw):
        for n, v in zip(self._inputs, args):
            setattr(self, n, v)
        for k, v in kw.items():
            setattr(self, k, v)
        self._body()

    def _body(self):
        pass


class FB_TON(_FB):
    def __init__(self, rt):
        self._rt = rt; self.v_in = False; self.v_pt = 0; self.v_q = False; self.v_et = 0
        self._t0 = 0; self._prev = False

    def _body(self):
        now = self._rt.now
        if self.v_in:
            if not self._prev:
                self._t0 = now
            et = now - self._t0
            self.v_q = et >= self.v_pt
            self.v_et = min(et, self.v_pt)
        else:
            self.v_q, self.v_et = False, 0
        self._prev = self.v_in


class FB_TOF(_FB):
    def __init__(self, rt):
        self._rt = rt; self.v_in = False; self.v_pt = 0; self.v_q = False; self.v_et = 0
        self._t0 = 0; self._prev = False; self._run = False

    def _body(self):
        now = self._rt.now
        if self.v_in:
            self.v_q, self.v_et, self._run = True, 0, False
        else:
            if self._prev:                       # falling edge starts the off-delay
                self._t0, self._run = now, True
            if self._run:
                et = now - self._t0
                if et >= self.v_pt:
                    self.v_q, self.v_et, self._run = False, self.v_pt, False
                else:
                    self.v_q, self.v_et = True, et
        self._prev = self.v_in


class FB_TP(_FB):
    def __init__(self, rt):
        self._rt = rt; self.v_in = False; self.v_pt = 0; self.v_q = False; self.v_et = 0
        self._t0 = 0; self._prev = False; self._run = False

    def _body(self):
        now = self._rt.now
        if self._run:
            et = now - self._t0
            if et >= self.v_pt:
                self._run, self.v_q, self.v_et = False, False, self.v_pt
            else:
                self.v_et = et
        elif self.v_in and not self._prev:
            self._run, self._t0, self.v_q, self.v_et = True, now, True, 0
        elif not self.v_in:
            self.v_et = 0
        self._prev = self.v_in


class FB_CTU(_FB):
    _low, _high = PRIM_INT["INT"]

    def __init__(self, rt):
        self._rt = rt; self.v_cu = False; self.v_reset = False; self.v_pv = 0; self.v_q = False; self.v_cv = 0
        self._prev = False

    def _body(self):
        if self.v_reset:
            self.v_cv = 0
        elif self.v_cu and not self._prev and self.v_cv < self._high:
            self.v_cv += 1
        self._prev = self.v_cu
        self.v_q = self.v_cv >= self.v_pv


class FB_CTD(_FB):
    _low, _high = PRIM_INT["INT"]

    def __init__(self, rt):
        self._rt = rt; self.v_cd = False; self.v_load = False; self.v_pv = 0; self.v_q = False; self.v_cv = 0
        self._prev = False

    def _body(self):
        if self.v_load:
            self.v_cv = self.v_pv
        elif self.v_cd and not self._prev and self.v_cv > self._low:
            self.v_cv -= 1
        self._prev = self.v_cd
        self.v_q = self.v_cv <= 0


class FB_CTUD(_FB):
    _low, _high = PRIM_INT["INT"]

    def __init__(self, rt):
        self._rt = rt; self.v_cu = self.v_cd = self.v_reset = self.v_load = False; self.v_pv = 0
        self.v_qu = self.v_qd = False; self.v_cv = 0; self._pu = self._pd = False

    def _body(self):
        if self.v_reset:
            self.v_cv = 0
        elif self.v_load:
            self.v_cv = self.v_pv
        else:
            up, down = self.v_cu and not self._pu, self.v_cd and not self._pd
            if up and not down and self.v_cv < self._high:       # both at once cancel each other
                self.v_cv += 1
            elif down and not up and self.v_cv > self._low:
                self.v_cv -= 1
        self._pu, self._pd = self.v_cu, self.v_cd
        self.v_qu, self.v_qd = self.v_cv >= self.v_pv, self.v_cv <= 0


class FB_R_TRIG(_FB):
    def __init__(self, rt):
        self._rt = rt; self.v_clk = False; self.v_q = False; self._prev = False

    def _body(self):
        self.v_q = self.v_clk and not self._prev
        self._prev = self.v_clk


class FB_F_TRIG(_FB):
    def __init__(self, rt):
        self._rt = rt; self.v_clk = False; self.v_q = False; self._prev = False

    def _body(self):                                # as in the standard: also TRUE if CLK is FALSE in the first call
        self.v_q = not self.v_clk and not self._prev
        self._prev = not self.v_clk


class FB_RS(_FB):                                    # reset dominant
    def __init__(self, rt):
        self._rt = rt; self.v_set = False; self.v_reset1 = False; self.v_q1 = False

    def _body(self):
        self.v_q1 = (not self.v_reset1) and (self.v_set or self.v_q1)


class FB_SR(_FB):                                    # set dominant
    def __init__(self, rt):
        self._rt = rt; self.v_set1 = False; self.v_reset = False; self.v_q1 = False

    def _body(self):
        self.v_q1 = self.v_set1 or ((not self.v_reset) and self.v_q1)


class FB_BLINK(_FB):                                 # CODESYS Util.BLINK
    def __init__(self, rt):
        self._rt = rt; self.v_enable = False; self.v_timelow = 0; self.v_timehigh = 0; self.v_out = False
        self._t0 = 0; self._prev = False

    def _body(self):
        now, period = self._rt.now, self.v_timelow + self.v_timehigh
        if self.v_enable and period > 0:
            if not self._prev:
                self._t0 = now
            self.v_out = (now - self._t0) % period >= self.v_timelow
        else:
            self.v_out = False
        self._prev = self.v_enable


FB_CLASSES = {}                         # class name in the generated code -> class


def type_string(t):
    """Type name in a signature -> type string of the monitor."""
    if t in PRIM_ALL:
        return t
    return "ARRAY" if t == "LREALS" else f"FB:{t}" if t in STD_FBS else f"ENUM:{t}"


def register(name, sig, cls):
    """Make a function block written in Python known to the compiler and to the generated code."""
    STD_FBS[name.upper()] = dict(sig, text=name)
    FB_CLASSES[f"FB_{name.upper()}"] = cls
    both = sig["inputs"] + sig["outputs"]
    cls._inputs = tuple(pyname(n) for n, _ in sig["inputs"])
    cls._outputs = tuple(pyname(n) for n, _ in sig["outputs"])
    cls._types = {pyname(n): type_string(t) for n, t in both}
    cls._names = {pyname(n): n for n, _ in both}


for _name, (_c, _t) in TYPED_COUNTERS.items():
    globals()[f"FB_{_name}"] = type(f"FB_{_name}", (globals()[f"FB_{_c}"],), dict(zip(("_low", "_high"), PRIM_INT[_t])))

for _name, _sig in list(STD_FBS.items()):
    register(_name, _sig, globals()[f"FB_{_name}"])


def runtime_namespace(rt):
    """Names visible to generated code, bound to one RT instance."""
    g = globals()
    ns = {k: v for k, v in g.items()
          if k.startswith(("_cv_", "_bf_", "FB_")) or k in
          ("_FB", "_Struct", "PLCArray", "_to_bcd", "_from_bcd", "PLCFault", "_f32", "_round", "_idiv", "_fdiv", "_div", "_mod", "_pow",
           "_and", "_or", "_xor", "_not", "_range", "_conv", "_itf", "math")}
    ns.update(FB_CLASSES)
    ns["_rt"] = rt
    ns["_wd"] = rt.wd
    ns["_bf_TIME"] = lambda: rt.now
    ns["_G"] = Globals()
    ns["_progs"] = {}
    return ns


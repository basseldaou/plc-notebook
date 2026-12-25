"""The virtual PLC: scan cycle on a simulated clock with an I/O process image."""
import html
import re

from . import motion
from .compiler import bare, compile_st
from .library import (_FB, _Struct, PIN_ALIASES, PLCArray, PLCFault, PRIM_ALL, RT, _conv, fmt_time, fmt_value,
                      plain, pyname, refill, runtime_namespace)

# ════════════════════════════════════════════════════════════════════════════
#  The virtual PLC:  load → scan cycle (read inputs / run program / write
#  outputs) on a simulated clock, with an I/O process image, tracing and
#  CODESYS-style fault handling.
# ════════════════════════════════════════════════════════════════════════════
def _type_default(ts):
    if ts == "BOOL": return False
    if ts in ("REAL", "LREAL"): return 0.0
    if ts == "STRING": return ""
    return 0


class VirtualPLC:
    def __init__(self, source, cycle_ms=10, name="PLC", max_loops=2_000_000, verbose=True, main=None, tasks=()):
        """tasks: config.Task objects, if the CONFIGURATION has more than one program for one cycle time"""
        self.source, self.cycle_ms, self.name, self.max_loops = source, int(cycle_ms), name, max_loops
        self.info = compile_st(source)                       # raises STCompileError
        if main:                                             # program chosen by the CONFIGURATION
            if main.upper() not in self.info["programs"]:
                raise KeyError(f"No PROGRAM named '{main}'")
            self.info["main"] = main.upper()
        self.tasks = sorted((t for t in tasks if t.programs), key=lambda t: t.priority)
        for t in self.tasks:
            for _, program in t.programs:
                if program not in self.info["programs"]:
                    raise KeyError(f"No PROGRAM named '{program}'")
            if t.single:
                var = self.info["globals"].get(t.single.upper())
                if var is None or var.type[1] != "BOOL":
                    raise KeyError(f"TASK {t.name}: SINGLE needs a BOOL variable from VAR_GLOBAL, not '{t.single}'")
        self.python = self.info["code"]
        self.line_map = self.info["line_map"]
        self._code = compile(self.python, "<st>", "exec")
        self._watch = []
        self.reset()
        if verbose:
            print(self.summary())

    # ── life-cycle ───────────────────────────────────────────────────────
    def reset(self):
        """Cold start: re-initialise every variable, clear the I/O image and the trace."""
        self.rt = rt = RT(self.max_loops)
        self._known = {}                           # path -> result of _resolve
        self.ns = ns = runtime_namespace(rt)
        exec(self._code, ns)
        self.G = ns["_G"]
        ns["_init_globals"](self.G, rt)
        self.progs = {}
        for pname, cls in ns["_PROGS"]:
            self.progs[pname] = ns["_progs"][pname] = ns[cls](rt)
        self._instances(rt)
        self.main = self.progs[self.info["main"]]
        self.enums = ns["_ENUMS"]
        self._binds, self._in_attr = [], {}
        for (addr, owner, attr, ts) in ns["_IO"]:
            d = {"I": "I", "Q": "Q"}.get(addr[1], None)
            if d is None:
                continue
            for obj in [self.G] if owner == "G" else self._copies[owner]:
                self._binds.append((addr, obj, attr, ts, d))
                rt.io[addr] = _type_default(ts) if d == "I" else getattr(obj, attr)
                if d == "I":
                    self._in_attr[(id(obj), attr)] = addr
        self.state, self.fault = "RUN", None
        self.trace = {"t": [], **{n: [] for n in self._watch}}
        self._getters = {n: self._make_getter(n) for n in self._watch}
        return self

    def _instances(self, rt):
        """The programs of the CONFIGURATION. The first instance of a PROGRAM is the one that carries its name."""
        self._copies = {name: [prog] for name, prog in self.progs.items()}
        self._plan, used = [], set()
        for t in self.tasks:
            objs = []
            for inst, program in t.programs:
                prog = self.progs[program]
                if program in used:
                    prog = self.ns[f"PRG_{program}"](rt)
                    self._copies[program].append(prog)
                used.add(program)
                self.progs.setdefault(inst.upper(), prog)
                objs.append(prog)
            self._plan.append([t, objs, 0])                 # last entry: time of the next start, or last SINGLE

    def _due(self):
        """Programs whose task is due in this step, most important task first."""
        for entry in self._plan:
            t, objs, last = entry
            if t.single:
                entry[2] = now = bool(getattr(self.G, pyname(t.single.upper())))
                due = now and not last
            else:
                due = self.rt.now >= last
                if due and t.interval_ms:                  # multiples of the interval, also after lost cycles
                    entry[2] = (self.rt.now // t.interval_ms + 1) * t.interval_ms
            if due:
                yield from objs

    def _retain(self):
        """{(program or "", name, type): (owner, attribute)} of all RETAIN variables with plain values."""
        def values(t):
            return t[0] in ("prim", "struct") or t[0] == "array" and values(t[3])
        groups = [("", self.G, self.info["globals"].values())]
        groups += [(p.name, self.progs[p.name], p.syms.values()) for p in self.info["pous"] if p.name in self.progs]
        return {(n, s.name, bare(s.type)): (obj, s.py) for n, obj, syms in groups for s in syms if s.retain and values(s.type)}

    def retained(self):
        return {k: plain(getattr(obj, attr)) for k, (obj, attr) in self._retain().items()}

    def restore(self, values):
        """Give RETAIN variables their old values back, if name and type are still the same."""
        for k, (obj, attr) in self._retain().items():
            if k in values:
                setattr(obj, attr, refill(getattr(obj, attr), values[k]))

    def summary(self):
        ins = [b for b in self._binds if b[4] == "I"]
        outs = [b for b in self._binds if b[4] == "Q"]
        pous = self.info["pous"]
        kinds = {k: sum(1 for p in pous if p.kind == k) for k in ("PROGRAM", "FUNCTION_BLOCK", "FUNCTION")}
        return (f"✔ Build OK — {kinds['PROGRAM']} program, {kinds['FUNCTION_BLOCK']} function block(s), "
                f"{kinds['FUNCTION']} function(s) | main = {self.info['main']} | cycle = {self.cycle_ms} ms | "
                f"{len(ins)} input(s), {len(outs)} output(s) mapped")

    # ── variable access by name ──────────────────────────────────────────
    def _resolve(self, path):
        """'t1.ET' / 'buf[2]' / 'm[1, 2]' / 'point.x' / 'Prog.x' -> (owner, attr, index, type_string)"""
        if path in self._known:
            return self._known[path]
        parts = [p for p in path.replace(" ", "").split(".") if p]
        cur = self.main
        if len(parts) > 1 and parts[0].upper() in self.progs:
            cur = self.progs[parts[0].upper()]
            parts = parts[1:]
        for i, part in enumerate(parts):
            m = re.fullmatch(r"(\w+)((?:\[-?\d+(?:,-?\d+)*\])*)", part)
            if not m:
                raise KeyError(f"Bad variable path '{path}'")
            attr, places = pyname(m.group(1).upper()), [int(x) for x in re.findall(r"-?\d+", m.group(2))]
            idx = places[0] if places else None
            attr = getattr(cur, "_alias", {}).get(attr, attr)
            if i == 0 and not hasattr(cur, attr):
                cur = self.G
            if not hasattr(cur, attr) and type(cur).__name__[3:] in PIN_ALIASES:
                attr = pyname(PIN_ALIASES[type(cur).__name__[3:]].get(m.group(1).upper(), ""))
            if not hasattr(cur, attr) or places and not isinstance(getattr(cur, attr), PLCArray):
                raise KeyError(f"No variable '{path}' (unknown '{m.group(1)}')")
            if len(places) > 1:                    # m[1, 2]: element 2 of the array m[1]
                cur = getattr(cur, attr)
                for n in places[:-1]:
                    cur = cur[n]
                    if not isinstance(cur, PLCArray):
                        raise KeyError(f"No variable '{path}' (too many indices)")
                attr, idx = "me", places[-1]
            if i == len(parts) - 1:
                if cur is self.G:
                    ts = self.ns["_GTYPES"].get(attr, "")
                else:
                    ts = getattr(cur, "_types", {}).get(attr, "")
                if idx is not None:
                    arr = getattr(cur, attr)
                    ts = arr.et
                found = cur, attr, idx, ts
                if i == 0 and len(places) < 2:     # not through instances: an interface variable can point to another one later
                    self._known[path] = found
                return found
            cur = getattr(cur, attr)
            if idx is not None:
                cur = cur[idx]
        raise KeyError(path)

    def get(self, path):
        if path.startswith("%"):
            return self.rt.io[path.upper()]
        owner, attr, idx, _ = self._resolve(path)
        v = getattr(owner, attr)
        return v[idx] if idx is not None else v

    def set(self, path, value):
        """Write a process input (%IX0.0) or force a variable by name."""
        if path.startswith("%"):
            addr = path.upper()
            if addr not in self.rt.io:
                raise KeyError(f"Address {addr} is not mapped by the program")
            self.rt.io[addr] = value
            return
        owner, attr, idx, ts = self._resolve(path)
        addr = self._in_attr.get((id(owner), attr))
        if addr:                                   # variable is fed from the input image
            self.rt.io[addr] = value
            return
        if ts in PRIM_ALL:
            value = _conv(ts, ts, value)
        if idx is not None:
            getattr(owner, attr)[idx] = value
        else:
            setattr(owner, attr, value)

    __getitem__ = get
    __setitem__ = set

    def fmt(self, path):
        if path.startswith("%"):
            return fmt_value(self.get(path))
        owner, attr, idx, ts = self._resolve(path)
        return fmt_value(self.get(path), ts, self.enums)

    # ── execution ────────────────────────────────────────────────────────
    def _cv_in(self, ts, v):
        return _conv(ts, ts, v) if ts in PRIM_ALL else v

    def scan(self, dt=None):
        """One PLC cycle on the simulated clock.  Returns False when the PLC is not running."""
        if self.state != "RUN":
            return False
        rt = self.rt
        dt = self.cycle_ms if dt is None else dt
        rt.loops = 0
        io = rt.io
        for addr, obj, attr, ts, d in self._binds:               # 1. read inputs
            if d == "I":
                setattr(obj, attr, self._cv_in(ts, io.get(addr, 0)))
        try:
            if rt.axes:
                motion.step(rt)
            if self._plan:                                        # 2. execute the programs
                for prog in self._due():
                    prog.call()
            else:
                self.main.call()
        except Exception as e:
            self._fault(e)
            return False
        for addr, obj, attr, ts, d in self._binds:               # 3. write outputs
            if d == "Q":
                io[addr] = getattr(obj, attr)
        if self._watch:
            self.trace["t"].append(rt.now)
            for n, g in self._getters.items():
                self.trace[n].append(self._read(g))
        rt.scan_count += 1
        rt.now += dt
        return True

    @staticmethod
    def _read(g):
        owner, attr, idx, _ = g
        v = getattr(owner, attr)
        return v[idx] if idx is not None else v

    def _fault(self, e):
        tb = e.__traceback__
        py_line = None
        while tb is not None:
            if tb.tb_frame.f_code.co_filename == "<st>":
                py_line = tb.tb_lineno
            tb = tb.tb_next
        st_line = self.line_map.get(py_line)
        text = self.source.splitlines()[st_line - 1].strip() if st_line else ""
        kind = "Runtime exception" if isinstance(e, PLCFault) else f"Internal error ({type(e).__name__})"
        self.state = "FAULT"
        self.fault = dict(message=str(e), st_line=st_line, st_text=text, time=self.rt.now,
                          scan=self.rt.scan_count, kind=kind)
        for addr, obj, attr, ts, d in self._binds:               # outputs fall back to their default
            if d == "Q":
                self.rt.io[addr] = _type_default(ts)
        print(f"⚠ PLC STOPPED — {kind}: {e}\n   at t = {fmt_time(self.rt.now)}, scan #{self.rt.scan_count}"
              + (f", ST line {st_line}:  {text}" if st_line else ""))

    def watch(self, *names):
        """Choose the signals recorded on every scan (variable names, 'fb.Member', or %addresses)."""
        self._watch = list(names)
        self.trace = {"t": [], **{n: [] for n in self._watch}}
        self._getters = {n: self._make_getter(n) for n in self._watch}
        return self

    def _make_getter(self, n):
        if n.startswith("%"):
            return (_IOProxy(self.rt.io, n.upper()), "value", None, "")
        return self._resolve(n)

    def auto_watch(self):
        """Default: every variable that is mapped to an I/O address, plus any FB outputs they feed."""
        names = []
        for addr, obj, attr, ts, d in self._binds:
            nm = getattr(obj, "_names", None)
            nm = nm.get(attr) if nm else self.ns["_GNAMES"].get(attr)
            names.append(nm or addr)
        return self.watch(*names)

    def run(self, seconds=None, ms=None, scans=None, events=(), stimulus=None, until=None):
        """Run for a simulated duration.

        events    : [(t_seconds, 'name_or_%addr', value), ...]  — applied when simulated time reaches t
        stimulus  : fn(plc, t_ms) called before every scan (closed-loop plant models, signal generators)
        until     : fn(plc) -> bool, stop early when it returns True
        """
        if self.state != "RUN":
            print(f"PLC is in state {self.state}; call reset() first.")
            return self
        if not self._watch:
            self.auto_watch()
        total = (scans * self.cycle_ms) if scans is not None else (ms if ms is not None else seconds * 1000)
        end = self.rt.now + total
        ev = sorted((e for e in events), key=lambda e: e[0])
        k = 0
        while self.rt.now < end and self.state == "RUN":
            while k < len(ev) and ev[k][0] * 1000 <= self.rt.now:
                e = ev[k]; k += 1
                e[1](self) if callable(e[1]) else self.set(e[1], e[2])
            if stimulus:
                stimulus(self, self.rt.now)
            self.scan()
            if until and until(self):
                break
        return self

    # ── introspection ────────────────────────────────────────────────────
    def variables(self):
        """Online-monitor table: list of dicts for the main program, FB outputs and globals."""
        rows = []
        addr_of = {(id(o), a): ad for ad, o, a, ts, d in self._binds}

        def add(obj, owner_name, prefix="", kind=""):
            names, types, kinds = obj._names, obj._types, getattr(obj, "_kinds", {})
            for attr, nm in names.items():
                v = getattr(obj, attr)
                ts = types.get(attr, "")
                if isinstance(v, _Struct):               # one row for each element
                    add(v, owner_name, f"{prefix}{nm}.", kinds.get(attr, kind))
                    continue
                rows.append(dict(name=prefix + nm, type=ts.split(":")[-1],
                                 value=fmt_value(v, ts, self.enums), address=addr_of.get((id(obj), attr), ""),
                                 scope=owner_name, kind=kinds.get(attr, kind)))
                if isinstance(v, _FB):
                    for o in v._outputs:
                        rows.append(dict(name=f"{prefix}{nm}.{v._names[o]}", type=v._types[o].split(":")[-1],
                                         value=fmt_value(getattr(v, o), v._types[o], self.enums),
                                         address="", scope=owner_name, kind="fb-out"))
        add(self.main, self.main._name if hasattr(self.main, "_name") else self.info["main"])
        for task in self.tasks:                          # further programs of the CONFIGURATION
            for inst, program in task.programs:
                prog = self.progs[inst.upper()]
                if prog is not self.main:
                    add(prog, inst, f"{inst}.")
        for attr, nm in self.ns["_GNAMES"].items():
            ts = self.ns["_GTYPES"][attr]
            v = getattr(self.G, attr)
            if isinstance(v, _Struct):
                add(v, "GVL", f"{nm}.", "global")
                continue
            rows.append(dict(name=nm, type=ts.split(":")[-1], value=fmt_value(v, ts, self.enums),
                             address=addr_of.get((id(self.G), attr), ""), scope="GVL", kind="global"))
        return rows

    def io_image(self):
        return {a: v for a, v in self.rt.io.items()}

    def show_python(self):
        """Print the generated Python with the originating ST line number on each line."""
        src = self.source.splitlines()
        for n, line in enumerate(self.python.splitlines(), 1):
            st = self.line_map.get(n)
            tag = f"ST{st:>3}" if st else "     "
            print(f"{n:>4} {tag} │ {line}")

    def _repr_html_(self):
        col = {"RUN": "#0a7d25", "FAULT": "#c0272d"}[self.state]
        h = [f"<div style='font-family:system-ui,sans-serif;font-size:13px'>",
             f"<b>{html.escape(self.name)}</b> &nbsp;<span style='color:{col};font-weight:600'>● {self.state}</span>"
             f" &nbsp; t = {fmt_time(self.rt.now)} &nbsp; scan #{self.rt.scan_count} &nbsp; cycle {self.cycle_ms} ms"]
        if self.fault:
            h.append(f"<div style='color:{col}'>{html.escape(self.fault['message'])} — ST line {self.fault['st_line']}: "
                     f"<code>{html.escape(self.fault['st_text'])}</code></div>")
        h.append("<table style='border-collapse:collapse;margin-top:6px'><tr>" + "".join(
            f"<th style='text-align:left;padding:2px 12px 2px 0;border-bottom:1px solid #8884'>{c}</th>"
            for c in ("Variable", "Type", "Value", "Address", "Class")) + "</tr>")
        for r in self.variables():
            h.append("<tr>" + "".join(f"<td style='padding:1px 12px 1px 0;font-family:monospace'>{html.escape(str(r[c]))}</td>"
                                      for c in ("name", "type", "value", "address", "kind")) + "</tr>")
        h.append("</table></div>")
        return "".join(h)

    def __repr__(self):
        return f"<VirtualPLC {self.name} {self.state} t={fmt_time(self.rt.now)} scans={self.rt.scan_count}>"


class _IOProxy:
    """Lets a '%IX0.0' address be traced like an attribute."""
    def __init__(self, io, addr):
        object.__setattr__(self, "io", io); object.__setattr__(self, "addr", addr)

    def __getattr__(self, _):
        return self.io[self.addr]


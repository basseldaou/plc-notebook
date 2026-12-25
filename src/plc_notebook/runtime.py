"""PLC runtime: a background process that owns the PLCs and serves every notebook.

Notebooks talk to it over TCP on 127.0.0.1, one JSON object per line. A random token in the
user's Jupyter runtime folder keeps other users and web pages out.
"""
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import socketserver
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .config import Task
from .engine import STError, VirtualPLC
from .engine.library import PRIM_ALL, PRIM_INT, WHOLE, _conv, fmt_date, fmt_time
from .engine.parser import VAR_SECTIONS, Parser, lex
from .network import NetworkError, digest as network_digest, make_network
from .project import locate
from .recorder import Recorder

IDLE_EXIT_S = float(os.environ.get("PLC_NOTEBOOK_IDLE_EXIT_S", "600"))
MAX_STEPS = 1_000_000
BATCH_STEPS = 500
MAX_ELEMENTS = 32                                    # longer arrays are data, not settings


class RuntimeFault(Exception):
    """An error message for the user."""


def runtime_dir():
    override = os.environ.get("PLC_NOTEBOOK_RUNTIME_DIR")
    if override:
        path = Path(override)
    else:
        from jupyter_core.paths import jupyter_runtime_dir
        path = Path(jupyter_runtime_dir())
    path.mkdir(parents=True, exist_ok=True)
    return path

DATES = ("DATE", "TOD", "DT")


def parse_value(ts, text, enums):
    """Literal typed by the user -> value of IEC type ts. Out-of-range values are rejected, not wrapped."""
    text = text.strip()
    bad = RuntimeFault(f"'{text}' is not a valid {ts.split(':')[-1]} value")
    if ts == "STRING":
        if len(text) >= 2 and text[0] == text[-1] == "'":
            try:
                toks = lex(text)
            except STError:
                raise bad from None
            return toks[0].val if len(toks) == 2 and toks[0].kind == "str" else text[1:-1]
        return text
    if ts.startswith("ENUM:"):
        members = {n: v for v, n in enums.get(ts[5:], {}).items()}
        name = text.upper().split(".")[-1]
        if name in members:
            return members[name]
        if re.fullmatch(r"-?\d+", text) and int(text) in members.values():
            return int(text)
        raise RuntimeFault(f"'{text}' is not one of: {', '.join(members)}")
    try:
        p = Parser(lex(text))
        node = p.parse_expr()
        if p.peek().kind != "eof":
            raise bad
    except STError:
        raise bad from None
    if node.k == "typed" and node.type == ts:            # INT#5
        node.k, node.real = "bool" if ts == "BOOL" and isinstance(node.val, bool) else "num", isinstance(node.val, float)
    if ts == "BOOL":
        if node.k == "bool":
            return node.val
        if node.k == "num" and node.val in (0, 1) and not node.real:
            return bool(node.val)
    elif ts in PRIM_INT and node.k == "num" and not node.real:
        lo, hi = PRIM_INT[ts]
        if not lo <= node.val <= hi:
            raise RuntimeFault(f"{node.val} is outside the {ts} range {lo}..{hi}")
        return node.val
    elif ts in ("REAL", "LREAL") and node.k == "num":
        try:
            value = _conv(ts, ts, node.val)
        except OverflowError:
            raise bad from None
        if math.isfinite(value):
            return value
    elif ts in ("TIME", "LTIME") and node.k == "time" or ts in DATES and node.k == "date" and node.type == ts:
        return node.val
    raise bad



def literal(ts, value, enums):
    """The exact opposite of parse_value: a value as it is written in Structured Text."""
    if ts == "BOOL":
        return "TRUE" if value else "FALSE"
    if ts in ("REAL", "LREAL"):
        if not math.isfinite(value):
            raise RuntimeFault("has no valid value at the moment")
        value = _conv(ts, ts, value)
        text = next(t for n in range(6, 18) if (t := f"{value:.{n}g}") and _conv(ts, ts, float(t)) == value)
        return text if re.search(r"[.e]", text) else text + ".0"
    if ts.startswith("ENUM:"):
        name = enums.get(ts[5:], {}).get(value)
        return name if name else str(value)
    if ts == "STRING":
        text = "".join({"$": "$$", "'": "$'", "\n": "$N", "\r": "$R", "\t": "$T"}.get(c, c) for c in value)
        return f"'{text}'"
    return fmt_time(value) if ts in ("TIME", "LTIME") else fmt_date(ts, value) if ts in DATES else str(value)


def assigned(toks):
    """Variables to which the code gives a value -> upper-case names"""
    found, depth, declares = set(), 0, False
    for k, t in enumerate(toks):
        if t.u in VAR_SECTIONS or t.u == "END_VAR":
            declares = t.u != "END_VAR"
        elif t.text in ("(", "["):
            depth += 1
        elif t.text in (")", "]"):
            depth -= 1
        elif t.text == "=>":
            found.add(toks[k + 1].u)
        elif t.text == ":=" and not declares and not depth:
            j = k - 1
            while j > 0:
                if toks[j].text == "]":              # values[i] :=
                    while j > 0 and toks[j].text != "[":
                        j -= 1
                    j -= 1
                elif toks[j - 1].text == ".":
                    j -= 2
                else:
                    break
            found.add(toks[j].u)
    return found


class PlcInstance:
    """One PLC with its own cyclic thread."""

    def __init__(self, name):
        self.name = name
        self.lock = threading.RLock()
        self.plc = None
        self.running = False
        self.wake = threading.Event()
        self.thread = None
        self.recorder = None

    # -- program -----------------------------------------------------------------
    def load(self, source, origins, cycle_ms, program, owner, digest, tasks=()):
        plc = VirtualPLC(source, cycle_ms=cycle_ms, name=self.name, verbose=False, main=program,
                         tasks=[Task(**t) for t in tasks])
        with self.lock:
            # A new PLC starts by itself, and so does a corrected program after a fault. STOP stays STOP.
            if self.plc:
                plc.restore(self.plc.retained())
            run = self.plc is None or self.running or self.plc.state == "FAULT"
            self.plc, self.origins, self.owner, self.digest = plc, origins, owner, digest
            self.program, self.source = ", ".join(p for t in plc.tasks for _, p in t.programs) or program, source
            syms = [s for p in plc.info["pous"] if p.name == plc.info["main"] for s in p.syms.values()]
            self.constants = {s.name for s in syms if s.const}
            self.constants |= {s.name for s in plc.info["globals"].values() if s.const and s.name not in
                               {x.name for x in syms}}
            self._clear_stats()
            self._new_recording()
            self._set_running(run)
            if self.thread is None:
                self.thread = threading.Thread(target=self._loop, name=f"plc-{self.name}", daemon=True)
                self.thread.start()

    def _new_recording(self):
        old = self.recorder
        self.recorder = Recorder(self.plc, old.epoch + 1 if old else 1, old.extra if old else ())

    def _clear_stats(self):
        self.overruns = 0
        self.last_us = self.max_us = 0.0

    def _set_running(self, on):
        self.running = on
        self.wake.set()

    @property
    def state(self):
        if self.plc.state == "FAULT":
            return "FAULT"
        return "RUN" if self.running else "STOP"

    # -- cycle -------------------------------------------------------------------
    def _scan(self):
        now = self.plc.rt.now
        t0 = time.perf_counter()
        ok = self.plc.scan()
        self.last_us = (time.perf_counter() - t0) * 1e6
        self.max_us = max(self.max_us, self.last_us)
        self.recorder.record(now)
        if not ok:
            self.running = False
        return ok

    def _loop(self):
        due = None
        while True:
            if not self.running:
                self.wake.wait()
                self.wake.clear()
                due = None
                continue
            now = time.perf_counter()
            if due is None:
                due = now
            if now < due:
                time.sleep(min(due - now, 0.05))
                continue
            with self.lock:
                if not self.running:
                    continue
                period = self.plc.cycle_ms / 1000
                self._scan()
                due += period
                missed = int((time.perf_counter() - due) / period)
                if missed > 0:
                    # Cycles are lost, but PLC time (timers) keeps following real time.
                    self.overruns += missed
                    self.plc.rt.now += missed * self.plc.cycle_ms
                    due += missed * period

    # -- online ------------------------------------------------------------------
    def control(self, action, count=1):
        if action == "step":
            if not 1 <= count <= MAX_STEPS:
                raise RuntimeFault(f"STEP allows 1 to {MAX_STEPS} cycles")
            with self.lock:
                self._require("STOP", "Stop the PLC before stepping")
            while count > 0:                         # release the lock now and then for other notebooks
                with self.lock:
                    self._require("STOP", "Stepping was interrupted")
                    for _ in range(min(count, BATCH_STEPS)):
                        if not self._scan():
                            return
                count -= BATCH_STEPS
            return
        with self.lock:
            if action == "run":
                if self.plc.state == "FAULT":
                    raise RuntimeFault("The PLC is in FAULT. RESET it first")
                self._set_running(True)
            elif action == "stop":
                self._set_running(False)
            elif action == "reset":
                self._set_running(False)
                kept = self.plc.retained()
                self.plc.reset()
                self.plc.restore(kept)
                self._clear_stats()
                self._new_recording()
            else:
                raise RuntimeFault(f"Unknown action {action}")

    def _require(self, state, message):
        if self.state != state:
            raise RuntimeFault(f"{message} (state: {self.state})")

    def write(self, items):
        """Write several variables between two cycles: all of them or none."""
        with self.lock:
            ready, wrong = [], []
            for path, text in items:
                try:
                    ready.append((path, self._ready(path, text)))
                except RuntimeFault as e:
                    wrong.append(e if len(items) == 1 else RuntimeFault(self._with_name(path, str(e))))
            if wrong:
                raise RuntimeFault("\n".join(map(str, wrong)))
            for path, value in ready:
                self.plc.set(path, value)

    @staticmethod
    def _with_name(path, message):
        return message if re.search(rf"(?<!\w){re.escape(path)}(?!\w)", message, re.I) else f"{path}: {message}"

    def _ready(self, path, text):
        """The value to write. Raises RuntimeFault if it is not possible."""
        if path.startswith("%"):
            addr = path.upper()
            ts = next((b[3] for b in self.plc._binds if b[0] == addr), None)
            if ts is None:
                raise RuntimeFault(f"Address {addr} is not used by the program")
        else:
            ts = self._type(path)
            if re.split(r"[.\[]", path.strip())[0].upper() in self.constants:
                raise RuntimeFault(f"{path} is a CONSTANT")
        if ts.startswith(WHOLE) or not ts:
            raise RuntimeFault(f"{path} cannot be written as a whole. Write one element or input")
        return parse_value(ts, text, self.plc.enums)

    def _type(self, path):
        try:
            self.plc.get(path)                       # also checks array bounds
            return self.plc._resolve(path)[3]
        except Exception as e:
            raise RuntimeFault(str(e.args[0]) if e.args else str(e)) from None

    def read(self, paths):
        with self.lock:
            rows = []
            for p in paths:
                if p.startswith("%"):
                    if p.upper() not in self.plc.rt.io:
                        raise RuntimeFault(f"Address {p.upper()} is not used by the program")
                    ts = next(b[3] for b in self.plc._binds if b[0] == p.upper())
                else:
                    ts = self._type(p)
                rows.append(dict(name=p, type=ts.split(":")[-1], value=self.plc.fmt(p), address=""))
            return dict(self.info(), variables=rows)

    def snapshot(self):
        with self.lock:
            # Block instances have no value of their own; their inputs and outputs are listed as members.
            rows = [r for r in self.plc.variables() if not r["value"].startswith("<")]
            for r in rows:
                r["writable"] = r["kind"] != "fb-out" and r["name"].upper() not in self.constants
                if r["type"] == "BOOL":
                    # An input shows its signal: the program sees a change only in the next cycle.
                    io = r["address"].startswith("%I")
                    r["on"] = bool(self.plc.rt.io[r["address"]]) if io else r["value"] == "TRUE"
            return dict(self.info(), variables=rows)

    def values(self, paths):
        """Raw values for a dashboard: [type, value, text] each. An input shows its signal, as in snapshot()."""
        with self.lock:
            rows = []
            for p in paths:
                ts = self._type(p)
                owner, attr, _, _ = self.plc._resolve(p)
                if ts.startswith(WHOLE):
                    a = self.plc.get(p)
                    rows.append([ts, None, f"{a.lo}..{a.hi} {a.et}" if ts == "ARRAY" else ""])
                    continue
                addr = self.plc._in_attr.get((id(owner), attr))
                v = self.plc.rt.io[addr] if addr else self.plc.get(p)
                if ts == "BOOL":
                    v = bool(v)
                elif isinstance(v, float) and not math.isfinite(v):
                    v = None
                rows.append([ts, v, self.plc.fmt(p)])
            return dict(info=self.info(), rows=rows)

    def compare(self, items):
        """Do these values fit, and does the PLC have them now? -> [present value, same, problem] each"""
        with self.lock:
            rows = []
            for path, text in items:
                try:
                    wanted = self._ready(path, text)
                    now, ts = self._now(path)
                    rows.append([literal(ts, now, self.plc.enums), now == wanted, ""])
                except RuntimeFault as e:
                    rows.append(["", False, self._with_name(path, str(e))])
            return dict(info=self.info(), rows=rows)

    def _now(self, path):
        """-> (value, type); of an input its signal"""
        ts = self._type(path)
        owner, attr, _, _ = self.plc._resolve(path)
        addr = self.plc._in_attr.get((id(owner), attr))
        return self.plc.rt.io[addr] if addr else self.plc.get(path), ts

    def setpoints(self):
        """Variables that the program only reads, so they are waiting for a value from outside -> [[name, value], ...]"""
        with self.lock:
            toks, main = lex(self.source), []
            inside = False
            for k, t in enumerate(toks):
                if t.u == "PROGRAM" and toks[k + 1].u == self.plc.info["main"].upper():
                    inside = True
                if inside:
                    main.append(t)
                if t.u == "END_PROGRAM":
                    inside = False
            rows, by_main, by_any = self.plc.variables(), assigned(main), assigned(toks)
            local = {r["name"].upper() for r in rows if r["kind"] != "global"}
            found = []
            for r in rows:
                name, key = r["name"], r["name"].upper().split(".")[0]      # an element counts as its structure
                if (r["address"] or r["kind"] == "fb-out" or key in self.constants
                        or key in (by_main if key in local else by_any)):
                    continue
                ts = self._type(name)
                paths = [name]
                if ts == "ARRAY":
                    a = self.plc.get(name)
                    if a.hi - a.lo >= MAX_ELEMENTS:
                        continue
                    paths = [f"{name}[{i}]" for i in range(a.lo, a.hi + 1)]
                for path in paths:
                    now, ts = self._now(path)
                    if ts in PRIM_ALL or ts.startswith("ENUM:"):
                        try:
                            found.append([path, literal(ts, now, self.plc.enums)])
                        except RuntimeFault:
                            pass
            return dict(info=self.info(), rows=found)

    def trace(self, wanted, epoch):
        with self.lock:
            try:
                data = self.recorder.read(wanted, epoch)
            except Exception as e:                   # unknown name or array index
                raise RuntimeFault(str(e.args[0]) if e.args else str(e)) from None
            return dict(data, info=self.info())

    def info(self):
        with self.lock:
            fault = None
            if self.plc.fault:
                f = self.plc.fault
                label, line = locate(self.origins, f["st_line"] or 0)
                fault = dict(message=f["message"], text=f["st_text"], where=f"{label}, line {line}" if label else "",
                             scan=f["scan"])
            return dict(name=self.name, state=self.state, program=self.program, cycle_ms=self.plc.cycle_ms,
                        time_ms=self.plc.rt.now, cycles=self.plc.rt.scan_count, overruns=self.overruns,
                        last_us=round(self.last_us, 1), max_us=round(self.max_us, 1), fault=fault,
                        owner=self.owner, digest=self.digest)


class Runtime:
    def __init__(self):
        self.lock = threading.RLock()
        self.plcs = {}                               # upper-case name -> PlcInstance
        self.networks = {}                           # upper-case name -> Network
        self.clients = {}                            # connection id -> owner id
        self.last_used = time.monotonic()

    def find(self, name):
        with self.lock:
            plc = self.plcs.get(name.upper())
            if plc is None:
                have = ", ".join(p.name for p in self.plcs.values()) or "none"
                raise RuntimeFault(f"No PLC named '{name}' in the runtime (available: {have})")
            return plc

    def handle(self, req, owner):
        op = req["op"]
        if op == "list":
            with self.lock:
                plcs = list(self.plcs.values())
            return [p.info() for p in plcs]
        if op == "download":
            return self._download(req, owner)
        if op == "networks":
            return self._configure(req["networks"], owner)
        if op in ("network", "telegrams", "telegram", "plug", "pcap"):
            return self._network(op, req)
        plc = self.find(req["name"])
        if op == "snapshot":
            return plc.snapshot()
        if op == "read":
            return plc.read(req["paths"])
        if op == "values":
            return plc.values(req["paths"])
        if op == "compare":
            return plc.compare(req["items"])
        if op == "setpoints":
            return plc.setpoints()
        if op == "trace":
            return plc.trace(req["signals"], req.get("epoch"))
        if op == "write":
            plc.write(req["items"])
            return None
        if op == "control":
            plc.control(req["action"], req.get("count", 1))
            return plc.info()
        raise RuntimeFault(f"Unknown request {op}")

    def _network(self, op, req):
        net = self.networks.get(req["name"].upper())
        if net is None:
            have = ", ".join(n.name for n in self.networks.values()) or "none"
            raise RuntimeFault(f"No network named '{req['name']}' (available: {have})")
        try:
            if op == "telegrams":
                return net.telegrams(req["since"], req["what"], req["limit"])
            if op == "telegram":
                return net.telegram(req["number"])
            if op == "pcap":
                return net.pcap()
            if op == "plug":
                net.plug(req["device"], req["on"])
            return net.state()
        except NetworkError as e:
            raise RuntimeFault("\n".join(e.args[0])) from None

    def _configure(self, specs, owner):
        """All networks of a notebook: starts new ones, keeps the same ones, ends the others. Nothing changes if one is wrong."""
        with self.lock:
            now, ready = {n.name.upper(): n for n in self.networks.values()}, []
            for spec in specs:
                old, key = now.get(spec["name"].upper()), network_digest(spec)
                if old and old.owner != owner and old.owner in self.clients.values():
                    raise RuntimeFault(f"Network '{old.name}' belongs to another open notebook ({old.owner}). Give this one a different name")
                if old and old.digest == key:
                    ready.append(old)
                    continue
                try:
                    ready.append(make_network(spec, self.plcs, owner, key))
                except NetworkError as e:
                    raise RuntimeFault(f"NETWORK {spec['name']} does not fit the PLCs:\n    " + "\n    ".join(e.args[0])) from None
            names = {n.name.upper() for n in ready}
            for key, old in now.items():
                if (key in names or old.owner == owner) and old not in ready:
                    self.networks.pop(key).close()
            for net in ready:
                net.owner = owner
                if net.name.upper() not in self.networks:
                    self.networks[net.name.upper()] = net
                    net.start()
            return [n.state() for n in ready]

    def _download(self, req, owner):
        name, key = req["name"], req["name"].upper()
        digest = hashlib.sha256(json.dumps([req["source"], req["cycle_ms"], req["program"], req.get("tasks")]).encode()).hexdigest()
        with self.lock:
            plc = self.plcs.get(key)
            if plc and plc.owner != owner and plc.owner in self.clients.values():
                raise RuntimeFault(f"PLC '{plc.name}' belongs to another open notebook ({plc.owner}). "
                                   f"Give this notebook's CONFIGURATION a different name")
            if plc and plc.digest == digest:
                plc.origins, plc.owner = req["origins"], owner
                return dict(plc.info(), changed=False)
            new = plc or PlcInstance(name)
            new.load(req["source"], req["origins"], req["cycle_ms"], req["program"], owner, digest, req.get("tasks") or ())
            self.plcs[key] = new
            return dict(new.info(), changed=True)


class _Handler(socketserver.StreamRequestHandler):
    disable_nagle_algorithm = True

    def handle(self):
        srv, rt = self.server, self.server.runtime
        self.connection.settimeout(10)
        try:
            hello = json.loads(self.rfile.readline(65536))
            if not hmac.compare_digest(str(hello.get("token", "")).encode(), srv.token.encode()):
                return
        except (OSError, ValueError, AttributeError):
            return
        self.connection.settimeout(None)
        owner = str(hello.get("owner"))
        with rt.lock:
            rt.clients[id(self)] = owner
        try:
            self._send(dict(ok=True, result=dict(version=__version__, pid=os.getpid())))
            for line in self.rfile:
                req = json.loads(line)
                if req["op"] == "shutdown":
                    self._send(dict(ok=True, result=None))
                    threading.Thread(target=srv.shutdown).start()
                    return
                try:
                    reply = dict(ok=True, result=rt.handle(req, owner))
                except RuntimeFault as e:
                    reply = dict(ok=False, error=str(e))
                except Exception as e:               # keep serving; the notebook shows the message
                    reply = dict(ok=False, error=f"Internal runtime error: {type(e).__name__}: {e}")
                self._send(reply)
        except OSError:
            pass
        finally:
            with rt.lock:
                rt.clients.pop(id(self), None)
                rt.last_used = time.monotonic()

    def _send(self, obj):
        self.wfile.write(json.dumps(obj).encode() + b"\n")


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False


def _lock_file(path):
    """Hold an operating-system lock for the life of the process; None if another runtime has it."""
    f = open(path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def main():
    folder = runtime_dir()
    lock = _lock_file(folder / "plc-runtime.lock")
    if lock is None:
        return 0                                     # another runtime is already serving
    server = _Server(("127.0.0.1", 0), _Handler)
    server.runtime, server.token = Runtime(), secrets.token_hex(32)
    state, tmp = folder / "plc-runtime.json", folder / f"plc-runtime.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(dict(port=server.server_address[1], token=server.token, pid=os.getpid()), f)
    os.replace(tmp, state)

    def idle_watch():
        rt = server.runtime
        while True:
            time.sleep(min(5, IDLE_EXIT_S))
            with rt.lock:
                idle = not rt.clients and time.monotonic() - rt.last_used > IDLE_EXIT_S
            if idle:
                server.shutdown()
                return
    threading.Thread(target=idle_watch, daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        state.unlink(missing_ok=True)
        lock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""IEC 61131-3 CONFIGURATION: PLC name, global variables, tasks and the programs they run."""
import math
import re
from dataclasses import dataclass, field

from .engine import STError
from .engine.parser import RESERVED, Parser, lex


@dataclass
class Task:
    name: str
    interval_ms: int | None = None      # None: starts when the variable in single becomes TRUE
    priority: int = 1                   # 0 comes first
    single: str | None = None
    programs: list = field(default_factory=list)      # [(instance name, PROGRAM in upper case)]


@dataclass
class Config:
    name: str
    cycle_ms: int = 10
    program: str | None = None      # None: PLC_PRG, or the only program
    task: str = "MainTask"
    priority: int = 1
    tasks: list = field(default_factory=list)         # all of them, if the CONFIGURATION names any
    globals: list = field(default_factory=list)       # VAR_GLOBAL blocks: [(text, line)]


class _ConfigParser(Parser):
    def __init__(self, text):
        super().__init__(lex(text))
        self.text = text

    def _globals(self, cfg):
        while self.is_kw("VAR_GLOBAL"):
            first = self.peek()
            self.parse_var_block()
            end = self.t[self.i - 1]
            cfg.globals.append((" " * (first.col - 1) + self.text[first.pos:end.pos + len(end.text)], first.line))

    def parse_config(self):
        self.expect_kw("CONFIGURATION")
        cfg = Config(self.ident().text)
        self._globals(cfg)
        self.expect_kw("RESOURCE")
        self.ident()
        self.expect_kw("ON")
        self.ident()
        self._globals(cfg)
        tasks, instances = {}, set()
        free = Task("(no task)", priority=1 << 30)
        while not self.is_kw("END_RESOURCE"):
            tok = self.peek()
            if self.accept_kw("TASK"):
                name = self.ident()
                if name.u in tasks:
                    self.err(f"Second TASK with the name {name.text}", name)
                tasks[name.u] = self._task_args(name)
            elif self.accept_kw("PROGRAM"):
                name = self.ident()
                if name.u in instances:
                    self.err(f"Second PROGRAM line with the name {name.text}", name)
                instances.add(name.u)
                task = free
                if self.accept_kw("WITH"):
                    t = self.ident()
                    task = tasks.get(t.u)
                    if task is None:
                        self.err(f"Unknown TASK '{t.text}' (declare it above the PROGRAM line)", t)
                self.expect_op(":")
                task.programs.append((name.text, self.ident().u))
            else:
                self.err(f"Expected TASK, PROGRAM or END_RESOURCE but found '{tok.text}'")
            self.expect_op(";")
        if not instances:
            self.err("Missing PROGRAM line, for example: PROGRAM Main WITH Fast : PLC_PRG;")
        self.expect_kw("END_RESOURCE")
        self.expect_kw("END_CONFIGURATION")
        cfg.tasks = [t for t in tasks.values() if t.programs] + [free] * bool(free.programs)
        periods = [t.interval_ms for t in cfg.tasks if t.interval_ms]
        # The PLC works in steps in which every interval fits a whole number of times.
        cfg.cycle_ms = math.gcd(*periods) if periods else 10
        first = min((t for t in cfg.tasks), key=lambda t: (t.interval_ms is None, t is free))
        cfg.task, cfg.priority, cfg.program = first.name, first.priority, first.programs[0][1]
        return cfg

    def _task_args(self, task):
        self.expect_op("(")
        interval, priority, single = None, 1, None
        while True:
            key = self.ident()
            self.expect_op(":=")
            val = self.next()
            if key.u == "INTERVAL":
                # The lexer rounds to whole milliseconds, so check the text for smaller units.
                if val.kind != "time" or val.val < 1 or re.search(r"\d(us|ns)|\.", val.text, re.I):
                    self.err("INTERVAL must be a time of at least T#1ms in whole milliseconds", val)
                interval = val.val
            elif key.u == "PRIORITY":
                if val.kind != "int":
                    self.err("PRIORITY must be a whole number", val)
                priority = val.val
            elif key.u == "SINGLE":
                if val.kind != "id" or val.u in RESERVED or val.u in ("TRUE", "FALSE"):
                    self.err("SINGLE needs a BOOL variable from VAR_GLOBAL", val)
                single = val.text
            else:
                self.err(f"Unsupported TASK setting '{key.text}' (use INTERVAL, SINGLE and PRIORITY)", key)
            if not self.accept_op(","):
                break
        self.expect_op(")")
        if interval is None and single is None:
            self.err("TASK needs an INTERVAL, for example INTERVAL := T#10ms", task)
        if interval is not None and single is not None:
            self.err("A TASK has either INTERVAL or SINGLE", task)
        return Task(task.text, interval, priority, single)


def parse_config(text):
    p = _ConfigParser(text)
    cfg = p.parse_config()
    if p.peek().kind != "eof":
        raise STError(f"Unexpected '{p.peek().text}'", p.peek().line, p.peek().col)
    return cfg

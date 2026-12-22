"""IEC 61131-3 CONFIGURATION: PLC name, task cycle time and the program the task runs."""
import re
from dataclasses import dataclass

from .engine import STError
from .engine.parser import Parser, lex


@dataclass
class Config:
    name: str
    cycle_ms: int = 10
    program: str | None = None      # None: PLC_PRG, or the only program
    task: str = "MainTask"
    priority: int = 1


class _ConfigParser(Parser):
    def parse_config(self):
        self.expect_kw("CONFIGURATION")
        cfg = Config(self.ident().text)
        self.expect_kw("RESOURCE")
        self.ident()
        self.expect_kw("ON")
        self.ident()
        tasks, program = {}, None
        while not self.is_kw("END_RESOURCE"):
            tok = self.peek()
            if self.accept_kw("TASK"):
                if tasks:
                    self.err("Only one TASK per PLC is supported so far", tok)
                task = self.ident()
                tasks[task.u] = (task.text, *self._task_args(task))
            elif self.accept_kw("PROGRAM"):
                if program:
                    self.err("Only one PROGRAM instance per PLC is supported so far", tok)
                self.ident()
                self.expect_kw("WITH")
                task = self.ident()
                if task.u not in tasks:
                    self.err(f"Unknown TASK '{task.text}' (declare it above the PROGRAM line)", task)
                self.expect_op(":")
                program = self.ident()
            else:
                self.err(f"Expected TASK, PROGRAM or END_RESOURCE but found '{tok.text}'")
            self.expect_op(";")
        if not program:
            self.err("Missing PROGRAM line, for example: PROGRAM Main WITH Fast : PLC_PRG;")
        self.expect_kw("END_RESOURCE")
        self.expect_kw("END_CONFIGURATION")
        cfg.task, cfg.cycle_ms, cfg.priority = next(iter(tasks.values()))
        cfg.program = program.u
        return cfg

    def _task_args(self, task):
        self.expect_op("(")
        interval, priority = None, 1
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
            else:
                self.err(f"Unsupported TASK setting '{key.text}' (use INTERVAL and PRIORITY)", key)
            if not self.accept_op(","):
                break
        self.expect_op(")")
        if interval is None:
            self.err("TASK needs an INTERVAL, for example INTERVAL := T#10ms", task)
        return interval, priority


def parse_config(text):
    p = _ConfigParser(lex(text))
    cfg = p.parse_config()
    if p.peek().kind != "eof":
        raise STError(f"Unexpected '{p.peek().text}'", p.peek().line, p.peek().col)
    return cfg

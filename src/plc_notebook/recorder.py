"""Records every PLC cycle for the signal viewer.

Only changes are stored, so a quiet signal costs nothing and no pulse is ever missed: a value holds from its
time stamp until the next one.
"""
import math

from .engine.library import WHOLE

MAX_CHANGES = 20_000        # kept per signal; older ones are dropped
CHUNK = 2_000               # per signal and request, so a large history does not delay the PLC cycle


class Channel:
    __slots__ = ("name", "type", "role", "owner", "attr", "index", "times", "values", "dropped", "last")

    def __init__(self, name, type_, role, owner, attr, index):
        self.name, self.type, self.role = name, type_, role
        self.owner, self.attr, self.index = owner, attr, index
        self.times, self.values, self.dropped = [], [], 0
        self.last = self                    # differs from every PLC value

    @property
    def kind(self):
        if self.type == "BOOL":
            return "bool"
        if self.type in ("TIME", "LTIME"):
            return "time"
        if self.type == "STRING":
            return "text"
        return "enum" if self.type.startswith("ENUM:") else "number"


class Recorder:
    def __init__(self, plc, epoch, extra=()):
        self.plc, self.epoch = plc, epoch   # the epoch changes when PLC time starts again at zero
        self.roles = {(id(o), a): "input" if d == "I" else "output" for _, o, a, _, d in plc._binds}
        self.channels = {}
        self.extra = []
        for row in plc.variables():
            if not row["value"].startswith(("<", "[", "(")):
                self._add(row["name"])
        for name in extra:
            try:
                self.want(name)
            except KeyError:
                pass                        # the variable is gone in the new program

    def _add(self, name):
        if name.startswith("%"):
            bind = next((b for b in self.plc._binds if b[0] == name.upper()), None)
            if bind is None:
                raise KeyError(f"Address {name.upper()} is not used by the program")
            _, owner, attr, type_, _ = bind
            index = None
        else:
            owner, attr, index, type_ = self.plc._resolve(name)
            self.plc.get(name)              # checks array bounds
        if not type_ or type_.startswith(WHOLE):
            raise KeyError(f"{name} cannot be shown as one signal. Choose one element or member, "
                           f"for example {name}.Q or {name}[1]")
        role = self.roles.get((id(owner), attr), "internal")
        ch = Channel(name, type_, role, owner, attr, index)
        self.channels[name.upper()] = ch
        return ch

    def want(self, name):
        """Channel for a name; starts recording it if it is not among the automatic ones."""
        ch = self.channels.get(name.upper())
        if ch is None:
            ch = self._add(name)
            self.extra.append(name)
        return ch

    def record(self, t):
        for ch in self.channels.values():
            v = getattr(ch.owner, ch.attr)
            if ch.index is not None:
                v = v[ch.index]
            if v != ch.last:
                ch.last = v
                ch.times.append(t)
                ch.values.append(v)
                if len(ch.times) >= 2 * MAX_CHANGES:
                    del ch.times[:MAX_CHANGES], ch.values[:MAX_CHANGES]
                    ch.dropped += MAX_CHANGES

    def read(self, wanted, epoch):
        """wanted: {name: number of changes already received} -> changes since then."""
        out, more = [], False
        for name, since in wanted.items():
            ch = self.want(name)
            oldest = ch.dropped + max(0, len(ch.times) - MAX_CHANGES)
            restart = epoch != self.epoch or since < oldest
            start = oldest if restart else since
            i = start - ch.dropped
            times, values = ch.times[i:i + CHUNK], ch.values[i:i + CHUNK]
            end = start + len(times)
            more |= end < ch.dropped + len(ch.times)
            sig = dict(name=name, label=ch.name, type=ch.type.split(":")[-1], kind=ch.kind, role=ch.role,
                       restart=restart, next=end, t=times,
                       v=[None if isinstance(v, float) and not math.isfinite(v) else v for v in values])
            if ch.kind == "enum":
                sig["labels"] = {str(k): n for k, n in self.plc.enums.get(ch.type[5:], {}).items()}
            out.append(sig)
        return dict(epoch=self.epoch, signals=out, more=more)

"""Motion control: simulated axes and function blocks after PLCopen Motion Control Part 1, version 2.0.

An axis is a variable of type AXIS_REF. The blocks give commands to it, and the axis moves on by itself in every
PLC cycle, before the program runs. All lengths are in the user's unit u (mm, degrees, ...), times in seconds.
"""
import math

from . import library
from .library import _FB, PLCArray, pyname
from .profile import Profile, move, ramp, reachable, travel

# Enumerations of the standard. Only MC_AXIS_STATE is ours; it is always written MC_AXIS_STATE.Standstill.
ENUMS = {
    "MC_BUFFER_MODE": ("mcAborting", "mcBuffered", "mcBlendingLow", "mcBlendingPrevious", "mcBlendingNext",
                       "mcBlendingHigh"),
    "MC_DIRECTION": ("mcPositiveDirection", "mcShortestWay", "mcNegativeDirection", "mcCurrentDirection"),
    "MC_SOURCE": ("mcSetValue", "mcActualValue"),
    "MC_START_MODE": ("mcAbsolute", "mcRelative", "mcRampIn"),
    "MC_AXIS_STATE": ("Disabled", "Standstill", "Homing", "Stopping", "DiscreteMotion", "ContinuousMotion",
                      "SynchronizedMotion", "ErrorStop"),
}
QUALIFIED_ENUMS = {"MC_AXIS_STATE"}
ABORTING, BUFFERED, LOW, PREVIOUS, NEXT, HIGH = range(6)
POSITIVE, SHORTEST, NEGATIVE, CURRENT = range(4)
(DISABLED, STANDSTILL, HOMING, STOPPING, DISCRETE, CONTINUOUS, SYNCHRONIZED, ERRORSTOP) = range(8)

# ErrorID values. The standard leaves the numbers to the supplier.
E_DISABLED, E_ERRORSTOP, E_STATE = 1, 2, 3
E_VELOCITY, E_ACCEL, E_POSITION, E_LIMIT, E_PARAMETER = 10, 11, 12, 13, 14
E_NOT_SYNC, E_MASTER, E_CAM_TABLE, E_CAM_START = 20, 21, 22, 23
E_DRIVE, E_SOFT_LIMIT, E_SYNC_VELOCITY, E_POWER = 30, 31, 32, 33
ERRORS = {
    E_DISABLED: "Axis is not powered: call MC_Power with Enable = TRUE",
    E_ERRORSTOP: "Axis is in ErrorStop: use MC_Reset",
    E_STATE: "Command is not allowed in this axis state",
    E_VELOCITY: "Velocity is 0 or above MaxVelocity",
    E_ACCEL: "Acceleration, Deceleration or Jerk is negative or above MaxAcceleration",
    E_POSITION: "Position is outside the modulo range",
    E_LIMIT: "Target is outside the software limits",
    E_PARAMETER: "Input value is not valid",
    E_NOT_SYNC: "Axis is not synchronized with a master",
    E_MASTER: "Master and slave are the same axis",
    E_CAM_TABLE: "Cam table needs 2 or more points with rising Master values, or CamTableID is not valid",
    E_CAM_START: "Slave is not at the start position of the cam: use mcRampIn or mcRelative",
    E_DRIVE: "Drive fault (SimFault)",
    E_SOFT_LIMIT: "Software limit",
    E_SYNC_VELOCITY: "Slave would have to exceed MaxVelocity",
    E_POWER: "Command ended because the axis went to ErrorStop",
}
MAX_QUEUE = 8


# ════════════════════════════════════════════════════════════════════════════
#  Commands: what an axis is doing. A function block keeps the command it gave and shows its state.
# ════════════════════════════════════════════════════════════════════════════
class Command:
    state = DISCRETE
    buffer_mode = ABORTING
    done = aborted = reached = False    # reached: InVelocity, InGear, InSync
    error = 0
    speed = 0.0                         # commanded speed, needed for blending

    def check(self, ax):                # inputs that can be judged at once
        return 0

    def begin(self, ax):                # -> error code
        return 0

    def advance(self, ax, dt):          # -> time left over when the command is finished within dt
        return 0.0

    @property
    def finished(self):
        return self.done or self.aborted or self.error != 0


class Result(Command):
    """Outcome of a block that acts at once and does not move the axis."""
    def __init__(self, error=0):
        self.error, self.done = error, not error


class _Dynamics(Command):
    """A command with acceleration limits. 0 means: use the limit of the axis."""
    use_override = False

    def __init__(self, acc=0.0, dec=0.0, jerk=0.0):
        self.acc, self.dec, self.jerk = acc, dec, jerk

    def check(self, ax):
        if not all(0 <= x <= ax.v_maxacceleration * (1 + 1e-9) for x in (self.acc, self.dec)) or not self.jerk >= 0:
            return E_ACCEL
        if not self.speed <= ax.v_maxvelocity * (1 + 1e-9):
            return E_VELOCITY
        return 0

    def limits(self, ax):
        top = ax.v_maxacceleration
        return self.acc or top, self.dec or top, self.jerk

    def follow(self, ax, segs):
        self.profile, self.time = Profile(ax.p, ax.v, segs), 0.0

    def run(self, ax, dt):
        self.time += dt
        ax.p, ax.v, ax.a = self.profile.at(self.time)


class Velocity(_Dynamics):
    """Change to a velocity and keep it: MC_MoveVelocity, and what remains after MC_GearOut and MC_CamOut."""
    state, use_override = CONTINUOUS, True

    def __init__(self, velocity, direction=POSITIVE, **k):
        super().__init__(**k)
        self.velocity, self.direction, self.speed = velocity, direction, abs(velocity)

    def check(self, ax):
        if not math.isfinite(self.velocity) or self.direction == SHORTEST:
            return E_PARAMETER
        return super().check(ax)

    def begin(self, ax):
        if self.direction == NEGATIVE or (self.direction == CURRENT and ax.v < 0):
            self.velocity = -self.velocity
        self.direction = POSITIVE       # settled, also when the override changes later
        self.follow(ax, ramp(ax.v, ax.a, self.velocity * ax.factor, *self.limits(ax)))
        self.reached = self.profile.total == 0
        return 0

    replan = begin

    def advance(self, ax, dt):
        self.run(ax, dt)
        self.reached = self.time >= self.profile.total - 1e-9
        return 0.0


class Halt(_Dynamics):
    """MC_Halt; with a different state also MC_Stop and the reaction to an axis error."""
    def begin(self, ax):
        self.follow(ax, ramp(ax.v, ax.a, 0.0, *self.limits(ax)))
        return 0

    def advance(self, ax, dt):
        self.run(ax, dt)
        left = self.time - self.profile.total
        if left < -1e-9:
            return 0.0
        ax.v = ax.a = 0.0
        self.done = True
        return max(0.0, left)


class Stop(Halt):
    state = STOPPING
    hold = True                         # Execute is still TRUE, so the axis stays in Stopping


class ErrorStop(Halt):
    state = ERRORSTOP


class Move(_Dynamics):
    """Go to a position: MC_MoveAbsolute, MC_MoveRelative, MC_MoveAdditive."""
    use_override = True

    def __init__(self, kind, value, speed, direction=SHORTEST, **k):
        super().__init__(**k)
        self.kind, self.value, self.speed, self.direction = kind, value, speed, direction
        self.target = None
        self.v_end = 0.0

    def check(self, ax):
        if not self.speed > 0:
            return E_VELOCITY
        if not math.isfinite(self.value):
            return E_PARAMETER
        if self.kind == "absolute" and ax.v_modulo > 0 and not 0 <= self.value < ax.v_modulo:
            return E_POSITION
        return super().check(ax)

    def resolve(self, ax, start, v, stop):
        """Target on the unwrapped position scale. stop: where the axis would come to rest from here."""
        if self.kind == "relative":
            return start + self.value
        if self.kind == "additive":
            return (ax.last_target if ax.last_target is not None else start) + self.value
        m = ax.v_modulo
        if m <= 0:
            return self.value
        way = self.direction
        if way == CURRENT:
            way = NEGATIVE if v < 0 else POSITIVE
        if way == SHORTEST:
            return start + (self.value - start + m / 2) % m - m / 2
        tol = 1e-9 * m
        if way == POSITIVE:
            return stop + (self.value - stop + tol) % m - tol
        return stop - (stop - self.value + tol) % m + tol

    def begin(self, ax):
        acc, dec, jerk = self.limits(ax)
        stop = ax.p + travel(ax.v, ramp(ax.v, ax.a, 0.0, acc, dec, jerk))
        self.target = self.resolve(ax, ax.p, ax.v, stop)
        if not ax.allowed(self.target):
            return E_LIMIT
        ax.last_target = self.target
        self.replan(ax)
        return 0

    def replan(self, ax):
        lim = self.limits(ax)
        dist = self.target - ax.p
        self.v_real = reachable(dist, ax.v, ax.a, self.v_end * ax.factor, *lim) if self.v_end else 0.0
        segs = move(dist, ax.v, ax.a, self.v_real, self.speed * ax.factor, *lim)
        self.waiting = segs is None                 # override 0: stand still, go on later
        self.follow(ax, ramp(ax.v, ax.a, 0.0, *lim) if self.waiting else segs)

    def blend(self, ax, nxt):
        """Choose the velocity at the end of this move for the buffered command that follows."""
        end = 0.0
        if nxt.buffer_mode >= LOW and isinstance(nxt, (Move, Velocity)):
            v1, v2 = self.speed, nxt.speed
            end = {LOW: min(v1, v2), PREVIOUS: v1, NEXT: v2, HIGH: max(v1, v2)}[nxt.buffer_mode]
            way = math.copysign(1.0, self.target - ax.p)
            if isinstance(nxt, Move):
                ahead = nxt.resolve(ax, self.target, way * end, self.target) - self.target
                acc, dec, jerk = nxt.limits(ax)
                if ahead * way <= 0:
                    end = 0.0                       # the next move goes back
                else:                               # it must be able to stop at its own target
                    end = abs(reachable_stop(abs(ahead), end, acc, dec, jerk))
            else:
                v = -nxt.velocity if nxt.direction == NEGATIVE else nxt.velocity
                if v * way <= 0:
                    end = 0.0
            end *= way
        if end != self.v_end:
            self.v_end = end
            self.replan(ax)

    def advance(self, ax, dt):
        self.run(ax, dt)
        left = self.time - self.profile.total
        if self.waiting or left < -1e-9:
            return 0.0
        ax.p, ax.v, ax.a = self.target, self.v_real, 0.0
        self.done = True
        self.arrive(ax)
        return max(0.0, left)

    def arrive(self, ax):
        pass


def reachable_stop(dist, v, acc, dec, jerk):
    """Highest velocity up to v from which the axis can stop within dist."""
    if travel(v, ramp(v, 0.0, 0.0, acc, dec, jerk)) <= dist:
        return v
    lo, hi = 0.0, v
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if travel(mid, ramp(mid, 0.0, 0.0, acc, dec, jerk)) <= dist else (lo, mid)
    return lo


class Home(Move):
    """Drive to the simulated reference switch and set the position there."""
    state, use_override = HOMING, False

    def __init__(self, position):
        super().__init__("relative", 0.0, 0.0)
        self.position = position

    def check(self, ax):
        self.speed = ax.v_homingvelocity
        if ax.v_modulo > 0 and not 0 <= self.position < ax.v_modulo:
            return E_POSITION
        return super().check(ax)

    def begin(self, ax):
        self.target = ax.v_simhomeposition - ax.shift       # the switch does not move with MC_SetPosition
        f, ax.factor = ax.factor, 1.0
        self.replan(ax)
        ax.factor = f
        return 0

    def arrive(self, ax):
        ax.set_position(self.position)
        ax.v_homed = True


class _Synchronized(_Dynamics):
    state = SYNCHRONIZED

    def __init__(self, master, source, **k):
        super().__init__(**k)
        self.master, self.source = master, source

    def check(self, ax):
        return E_MASTER if self.master is ax else super().check(ax)

    def master_now(self):
        """Master position on the machine scale (not changed by MC_SetPosition), velocity, acceleration."""
        m = self.master
        return (m.act_p + m.shift, m.act_v, 0.0) if self.source == 1 else (m.p + m.shift, m.v, m.a)


class Gear(_Synchronized):
    def __init__(self, master, source, num, den, **k):
        super().__init__(master, source, **k)
        self.num, self.den = num, den

    def check(self, ax):
        return E_PARAMETER if self.den == 0 or self.num == 0 else super().check(ax)

    def begin(self, ax):
        self.ratio = self.num / self.den
        self.advance(ax, 0.0)
        return 0

    def advance(self, ax, dt):
        mp, mv, ma = self.master_now()
        if not self.reached:                        # catch up with the master's velocity, not with lost distance
            pr = Profile(ax.p, ax.v, ramp(ax.v, ax.a, self.ratio * mv, *self.limits(ax)))
            ax.p, ax.v, ax.a = pr.at(dt)
            if pr.total > dt + 1e-12:
                return 0.0
            self.reached = True
            self.offset = ax.p + ax.shift - self.ratio * mp
        ax.p, ax.v, ax.a = self.ratio * mp + self.offset - ax.shift, self.ratio * mv, self.ratio * ma
        return 0.0


class Cam(_Synchronized):
    def __init__(self, ident, start_mode, m_offset, s_offset, m_scale, s_scale, master, source):
        super().__init__(master, source)
        self.ident, self.start_mode = ident, start_mode
        self.m_offset, self.s_offset, self.m_scale, self.s_scale = m_offset, s_offset, m_scale, s_scale
        self.end_of_profile = False

    def check(self, ax):
        if not 1 <= self.ident <= len(ax._rt.cams):
            return E_CAM_TABLE
        if self.m_scale == 0 or self.s_scale == 0:
            return E_PARAMETER
        return super().check(ax)

    def curve(self, mp, mv, ma):
        """Slave set point from the table for a master position."""
        t = self.table
        x = (mp - self.m_base) / self.m_scale + self.m_offset
        first, length = t.xs[0], t.xs[-1] - t.xs[0]
        turn = math.floor((x - first) / length + 1e-12) if t.periodic else 0
        if self.turn is None:
            self.turn0 = turn
        self.end_of_profile = (self.turn is not None and turn != self.turn) if t.periodic else x >= t.xs[-1] - 1e-9
        self.turn = turn
        y, d1, d2 = t.at(x - turn * length)
        y += (turn - self.turn0) * (t.ys[-1] - t.ys[0])     # the slave advances if the table does not end at its start
        k, w = self.s_scale, mv / self.m_scale
        return k * y + self.s_offset, k * d1 * w, k * (d2 * w * w + d1 * ma / self.m_scale)

    def begin(self, ax):
        self.table, self.turn = ax._rt.cams[self.ident - 1], None
        mp, mv, ma = self.master_now()
        t = self.table
        self.m_base = self.master.shift if t.m_absolute else mp - t.xs[0] * self.m_scale
        if t.m_absolute and self.master.v_modulo > 0:       # use the position within the current turn
            self.m_base += math.floor((mp - self.m_base) / self.master.v_modulo + 1e-12) * self.master.v_modulo
        self.s_base = 0.0
        y, v, a = self.curve(mp, mv, ma)
        relative = self.start_mode == 1 or not t.s_absolute
        if relative:
            self.s_base = ax.p + ax.shift - (y - self.s_offset)
            gap = -self.s_offset if self.s_offset else 0.0
        else:
            self.s_base = ax.shift
            gap = ax.p - y
            if ax.v_modulo > 0:
                m = ax.v_modulo
                near = (gap + m / 2) % m - m / 2
                self.s_base += gap - near
                gap = near
            if self.start_mode == 0 and abs(gap) > 1e-3:
                return E_CAM_START
        # The rest of the way is made up by a second motion on top of the cam, with half of the axis limits.
        dv, vmax, acc = ax.v - v, ax.v_maxvelocity / 2, ax.v_maxacceleration / 2
        self.catch_up = Profile(gap, dv, move(-gap, dv, 0.0, 0.0, vmax, acc, acc, 0.0))
        self.time = 0.0
        self.reached = self.catch_up.total < 1e-9
        return 0

    def advance(self, ax, dt):
        y, v, a = self.curve(*self.master_now())
        self.time += dt
        e = ev = ea = 0.0
        if self.time < self.catch_up.total:
            e, ev, ea = self.catch_up.at(self.time)
        else:
            self.reached = True
        ax.p, ax.v, ax.a = y + self.s_base - ax.shift + e, v + ev, a + ea
        return 0.0


# ════════════════════════════════════════════════════════════════════════════
#  AXIS_REF: a simulated drive with its state machine
# ════════════════════════════════════════════════════════════════════════════
class AXIS_REF(_FB):
    SIG = dict(
        inputs=[("Modulo", "LREAL"), ("MaxVelocity", "LREAL"), ("MaxAcceleration", "LREAL"),
                ("SoftLimitEnable", "BOOL"), ("SoftLimitNegative", "LREAL"), ("SoftLimitPositive", "LREAL"),
                ("HomingVelocity", "LREAL"), ("SimHomePosition", "LREAL"), ("SimLag", "TIME"), ("SimFault", "BOOL")],
        outputs=[("ActualPosition", "LREAL"), ("ActualVelocity", "LREAL"), ("CommandedPosition", "LREAL"),
                 ("CommandedVelocity", "LREAL"), ("CommandedAcceleration", "LREAL"), ("State", "MC_AXIS_STATE"),
                 ("Homed", "BOOL"), ("AxisErrorID", "WORD"), ("ErrorText", "STRING")])

    def __init__(self, rt):
        self._rt = rt
        self.v_modulo = 0.0
        self.v_maxvelocity, self.v_maxacceleration = 1000.0, 10000.0
        self.v_softlimitenable, self.v_softlimitnegative, self.v_softlimitpositive = False, 0.0, 0.0
        self.v_homingvelocity, self.v_simhomeposition = 50.0, 0.0
        self.v_simlag, self.v_simfault = 0, False
        self.v_homed, self.v_axiserrorid, self.v_errortext = False, 0, ""
        self.p = self.v = self.a = 0.0  # set values; p is unwrapped, also on a modulo axis
        self.act_p = self.act_v = 0.0
        self.shift = 0.0                # machine position = p + shift
        self.factor = 1.0               # velocity override
        self.powered = self.known = False
        self.active, self.queue = None, []
        self.last_target = None
        self.stamp = None
        self.refresh()

    def _body(self):                    # X(MaxVelocity := 500.0);  sets up the axis
        self.join()

    def join(self):
        """Take part in the cyclic motion, from the first use on."""
        if not self.known:
            self.known = True
            if not self._rt.axes:
                self._rt.motion_time = self._rt.now
            self._rt.axes.append(self)
        return self

    # -- state ---------------------------------------------------------------------
    @property
    def state(self):
        if self.v_axiserrorid:
            return ERRORSTOP
        if not self.powered:
            return DISABLED
        return self.active.state if self.active else STANDSTILL

    def refresh(self):
        def shown(p):
            if self.v_modulo > 0:
                p = p % self.v_modulo
                return 0.0 if self.v_modulo - p < 1e-9 * self.v_modulo else p
            return p
        self.v_commandedposition, self.v_actualposition = shown(self.p), shown(self.act_p)
        self.v_commandedvelocity, self.v_actualvelocity = self.v, self.act_v
        self.v_commandedacceleration = self.a
        self.v_state = self.state

    def allowed(self, p):
        return not self.v_softlimitenable or self.v_softlimitnegative - 1e-6 <= p <= self.v_softlimitpositive + 1e-6

    def note(self, code):
        self.v_errortext = ERRORS[code]
        return code

    # -- commands --------------------------------------------------------------------
    def submit(self, cmd, mode=ABORTING):
        cmd.buffer_mode = mode
        cmd.error = self._refuse(cmd, mode)
        if not cmd.error:
            if self.active is None or mode == ABORTING:
                cmd.error = self._start(cmd, self._abort)
            elif len(self.queue) >= MAX_QUEUE:
                cmd.error = E_STATE
            else:
                self.queue.append(cmd)
                self._blend()
        if cmd.error:
            self.note(cmd.error)
        self.refresh()
        return cmd

    def _refuse(self, cmd, mode):
        state = self.state
        if state == ERRORSTOP:
            return E_ERRORSTOP
        if state == DISABLED:
            return E_DISABLED
        if not 0 <= mode <= HIGH:
            return E_PARAMETER
        if not isinstance(cmd, Stop):
            waits = mode != ABORTING and self.active is not None
            if state == STOPPING or (state == HOMING and not waits):
                return E_STATE
            if isinstance(cmd, Home) and state != STANDSTILL and not waits:
                return E_STATE
        elif state == STOPPING:
            return E_STATE
        return cmd.check(self)

    def _start(self, cmd, clear=lambda: None):
        last = self.last_target
        if not isinstance(cmd, Move):
            self.last_target = None
        code = cmd.begin(self)
        if code:
            self.last_target = last
            return code
        clear()
        self.active = cmd
        return 0

    def _abort(self, error=0):
        for c in [self.active, *self.queue]:
            if c and not c.finished:
                c.aborted, c.error = not error, error
        self.active, self.queue = None, []

    def _blend(self):
        if isinstance(self.active, Move) and self.queue:
            self.active.blend(self, self.queue[0])

    def fail(self, code):
        """Axis error: everything ends, the axis brakes with its highest deceleration."""
        if self.active and not self.active.finished:
            self.active.error = code
        self._abort(E_POWER)
        self.v_axiserrorid = self.note(code)
        self.active = ErrorStop()
        self.active.begin(self)

    def power(self, on):
        self.join()
        if self.powered and not on:                 # the drive brakes and holds; there is no coasting
            if not self.v_axiserrorid:
                self._abort()
            self.v = self.a = 0.0
            self.active = None
        self.powered = on
        self.refresh()

    def reset(self):
        self.v_axiserrorid, self.v_errortext, self.active = 0, "", None
        self.refresh()

    def set_position(self, value):
        """Give the present position a new value. The axis does not move, nor does the end of a running move."""
        delta = value - self.p
        self.shift -= delta
        self.p += delta
        self.act_p += delta
        self.last_target = None
        if isinstance(self.active, Move) and not self.active.done:
            self.active.target += delta
        if isinstance(self.active, _Dynamics) and not isinstance(self.active, _Synchronized) and not self.active.done:
            self.active.profile = Profile(self.p, self.v, [])   # replaced below
            self.active.replan(self) if hasattr(self.active, "replan") else self.active.begin(self)
        self.refresh()

    def set_override(self, factor):
        if factor != self.factor:
            self.factor = factor
            if getattr(self.active, "use_override", False):
                self.active.replan(self)

    # -- cyclic ------------------------------------------------------------------------
    def step(self, dt, stamp):
        if self.stamp == stamp:
            return
        self.stamp = stamp
        for c in [self.active, *self.queue]:        # masters move first
            if isinstance(c, _Synchronized) and c.master.known:
                c.master.step(dt, stamp)
        if self.v_simfault and not self.v_axiserrorid:
            self.fail(E_DRIVE)
        before, left = (self.p, self.v, self.a), dt
        while self.active and left >= 0:
            cmd = self.active
            left = cmd.advance(self, left)
            if not cmd.done and not (cmd.reached and self.queue):
                break
            if isinstance(cmd, ErrorStop) or (isinstance(cmd, Stop) and cmd.hold):
                break
            if not self.queue:
                self.active = None
                break
            nxt = self.queue.pop(0)
            if not cmd.done:                        # an endless command makes way for the next one
                cmd.aborted = True
            code = self._start(nxt)
            if code:
                nxt.error = code
                self.fail(code)
                break
            self._blend()
        if self.active is None:
            self.v = self.a = 0.0
        self._guard(before, dt)
        if self.v_simlag > 0:                       # drive and mechanics follow with a first-order lag
            k = 1 - math.exp(-dt * 1000 / self.v_simlag)
            self.act_p += (self.p - self.act_p) * k
            self.act_v += (self.v - self.act_v) * k
        else:
            self.act_p, self.act_v = self.p, self.v
        self.refresh()

    def _guard(self, before, dt):
        if self.v_axiserrorid or self.active is None:
            return
        if self.active.state == SYNCHRONIZED and abs(self.v) > self.v_maxvelocity * 1.001:
            self.fail(E_SYNC_VELOCITY)
        elif self.v_softlimitenable and self.v and self.active.state != HOMING:
            top = self.v_maxacceleration
            rest = self.p + travel(self.v, ramp(self.v, 0.0, 0.0, top, top, 0.0))
            if (self.v > 0 and rest > self.v_softlimitpositive + 1e-6) or \
                    (self.v < 0 and rest < self.v_softlimitnegative - 1e-6):
                # Brake from where the axis was one cycle ago: from there it still stops within the limit.
                self.p, self.v, self.a = before
                self.fail(E_SOFT_LIMIT)
                self.active.advance(self, dt)


def step(rt):
    """Move all axes up to the present PLC time."""
    dt, rt.motion_time = (rt.now - rt.motion_time) / 1000, rt.now
    if dt > 0:
        for ax in rt.axes:
            ax.step(dt, rt.now)


# ════════════════════════════════════════════════════════════════════════════
#  Cam tables
# ════════════════════════════════════════════════════════════════════════════
class MC_CAM_REF(_FB):
    """Points of a cam. Between them the slave starts and ends at rest (polynomial of degree 5) or moves in a line."""
    SIG = dict(inputs=[("Master", "LREALS"), ("Slave", "LREALS"), ("Linear", "BOOL")], outputs=[])

    def __init__(self, rt):
        self._rt = rt
        self.v_master = PLCArray(1, 2, [], "LREAL", float)
        self.v_slave = PLCArray(1, 2, [], "LREAL", float)
        self.v_linear = False


class CamTable:
    def __init__(self, ref, periodic, m_absolute, s_absolute):
        self.xs, self.ys, self.linear = list(ref.v_master), list(ref.v_slave), ref.v_linear
        self.periodic, self.m_absolute, self.s_absolute = periodic, m_absolute, s_absolute

    @property
    def valid(self):
        return len(self.xs) == len(self.ys) >= 2 and all(a < b for a, b in zip(self.xs, self.xs[1:])) \
            and all(map(math.isfinite, self.xs + self.ys))

    def at(self, x):
        """Slave position and its first and second derivative by the master position."""
        xs, ys = self.xs, self.ys
        if x < xs[0]:
            return ys[0], 0.0, 0.0
        if x >= xs[-1]:
            return ys[-1], 0.0, 0.0
        i = next(i for i in range(1, len(xs)) if x < xs[i])
        w, h = xs[i] - xs[i - 1], ys[i] - ys[i - 1]
        u = (x - xs[i - 1]) / w
        if self.linear:
            return ys[i - 1] + h * u, h / w, 0.0
        return (ys[i - 1] + h * u ** 3 * (10 - 15 * u + 6 * u * u), h / w * 30 * u * u * (1 - u) ** 2,
                h / (w * w) * 60 * u * (1 - u) * (1 - 2 * u))


# ════════════════════════════════════════════════════════════════════════════
#  Function blocks
# ════════════════════════════════════════════════════════════════════════════
DEFAULTS = {"BOOL": False, "INT": 0, "UINT": 0, "WORD": 0, "LREAL": 0.0, "STRING": ""}
ERR = [("Error", "BOOL"), ("ErrorID", "WORD")]
MOVING = [("Busy", "BOOL"), ("Active", "BOOL"), ("CommandAborted", "BOOL"), *ERR]
RAMPS = [("Acceleration", "LREAL"), ("Deceleration", "LREAL"), ("Jerk", "LREAL")]
MODE = ("BufferMode", "MC_BUFFER_MODE")


class _MC(_FB):
    start = {}                          # initial values that differ from 0

    def __init__(self, rt):
        self._rt = rt
        for n, t in self.SIG["inputs"] + self.SIG["outputs"]:
            setattr(self, pyname(n), self.start.get(n, DEFAULTS.get(t, None if t == "AXIS_REF" else 0)))
        self.prev, self.cmd, self.shown = False, None, False


class _Execute(_MC):
    """Rising edge of Execute starts the command. The outputs stay while Execute is TRUE, at least for one cycle."""
    main = "v_done"

    def _body(self):
        rising, self.prev = self.v_execute and not self.prev, self.v_execute
        if rising:
            self.cmd, self.shown = self.make(), False
        self.poll()
        self.show()

    def poll(self):
        pass

    def show(self):
        c = self.cmd
        if c is not None and c.finished and self.shown and not self.v_execute:
            c = self.cmd = None
        for n in self._outputs:
            setattr(self, n, 0 if n == "v_errorid" else False)
        if c is None:
            return
        if c.finished:
            self.shown = True
            self.v_done_like(c)
        else:
            self.v_busy = True
            ax = self.moving_axis()
            if hasattr(type(self), "HAS_ACTIVE") and ax is not None:
                self.v_active = c is ax.active
            if self.main != "v_done":
                setattr(self, self.main, c.reached)

    def v_done_like(self, c):
        if c.error:
            self.v_error, self.v_errorid = True, c.error
        elif c.aborted:
            self.v_commandaborted = True
        elif self.main == "v_done":
            self.v_done = True

    def moving_axis(self):
        return getattr(self, "v_axis", None) or getattr(self, "v_slave", None)

    def ramps(self):
        return dict(acc=self.v_acceleration, dec=self.v_deceleration, jerk=self.v_jerk)


class MC_Power(_MC):
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Enable", "BOOL")],
               outputs=[("Status", "BOOL"), ("Valid", "BOOL"), *ERR])

    def _body(self):
        ax = self.v_axis
        ax.power(self.v_enable)
        self.v_status, self.v_valid = ax.powered, True
        self.v_error, self.v_errorid = ax.v_axiserrorid != 0, ax.v_axiserrorid


class MC_Reset(_Execute):
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL")],
               outputs=[("Done", "BOOL"), ("Busy", "BOOL"), *ERR])

    def make(self):
        self.v_axis.join()
        return Command()

    def poll(self):
        ax, c = self.v_axis, self.cmd
        if c is None or c.finished:
            return
        if ax.v_simfault:                           # the cause is still there
            c.error = ax.note(E_DRIVE)
        elif not ax.v_axiserrorid:
            c.done = True
        elif ax.v == 0:
            ax.reset()
            c.done = True


class MC_Home(_Execute):
    HAS_ACTIVE = True
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL"), ("Position", "LREAL"), MODE],
               outputs=[("Done", "BOOL"), *MOVING])

    def make(self):
        return self.v_axis.join().submit(Home(self.v_position), self.v_buffermode)


class MC_Stop(_Execute):
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL"), ("Deceleration", "LREAL"), ("Jerk", "LREAL")],
               outputs=[("Done", "BOOL"), ("Busy", "BOOL"), ("CommandAborted", "BOOL"), *ERR])

    def make(self):
        return self.v_axis.join().submit(Stop(dec=self.v_deceleration, jerk=self.v_jerk))

    def poll(self):
        c, ax = self.cmd, self.v_axis
        if isinstance(c, Stop):
            c.hold = self.v_execute
            if c.done and not c.hold and ax.active is c:
                ax.active = None
                ax.refresh()


class MC_Halt(_Execute):
    HAS_ACTIVE = True
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL"), ("Deceleration", "LREAL"), ("Jerk", "LREAL"), MODE],
               outputs=[("Done", "BOOL"), *MOVING])

    def make(self):
        return self.v_axis.join().submit(Halt(dec=self.v_deceleration, jerk=self.v_jerk), self.v_buffermode)


class MC_MoveAbsolute(_Execute):
    HAS_ACTIVE = True
    start = {"Direction": SHORTEST}
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL"), ("Position", "LREAL"), ("Velocity", "LREAL"), *RAMPS,
                       ("Direction", "MC_DIRECTION"), MODE],
               outputs=[("Done", "BOOL"), *MOVING])

    def make(self):
        return self.v_axis.join().submit(Move("absolute", self.v_position, self.v_velocity, self.v_direction,
                                              **self.ramps()), self.v_buffermode)


class MC_MoveRelative(_Execute):
    HAS_ACTIVE = True
    kind = "relative"
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL"), ("Distance", "LREAL"), ("Velocity", "LREAL"), *RAMPS,
                       MODE],
               outputs=[("Done", "BOOL"), *MOVING])

    def make(self):
        return self.v_axis.join().submit(Move(self.kind, self.v_distance, self.v_velocity, **self.ramps()),
                                         self.v_buffermode)


class MC_MoveAdditive(MC_MoveRelative):
    kind = "additive"


class MC_MoveVelocity(_Execute):
    HAS_ACTIVE = True
    main = "v_invelocity"
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL"), ("Velocity", "LREAL"), *RAMPS,
                       ("Direction", "MC_DIRECTION"), MODE],
               outputs=[("InVelocity", "BOOL"), *MOVING])

    def make(self):
        return self.v_axis.join().submit(Velocity(self.v_velocity, self.v_direction, **self.ramps()), self.v_buffermode)


class MC_SetPosition(_Execute):
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Execute", "BOOL"), ("Position", "LREAL"), ("Relative", "BOOL")],
               outputs=[("Done", "BOOL"), ("Busy", "BOOL"), *ERR])

    def make(self):
        ax, value = self.v_axis.join(), self.v_position
        if not math.isfinite(value):
            return Result(ax.note(E_PARAMETER))
        if self.v_relative:
            value += ax.p
        elif ax.v_modulo > 0 and not 0 <= value < ax.v_modulo:
            return Result(ax.note(E_POSITION))
        if ax.state == HOMING:
            return Result(ax.note(E_STATE))
        ax.set_position(value)
        return Result()


class MC_GearIn(_Execute):
    HAS_ACTIVE = True
    main = "v_ingear"
    start = {"RatioNumerator": 1, "RatioDenominator": 1}
    SIG = dict(inputs=[("Master", "AXIS_REF"), ("Slave", "AXIS_REF"), ("Execute", "BOOL"), ("RatioNumerator", "INT"),
                       ("RatioDenominator", "UINT"), ("MasterValueSource", "MC_SOURCE"), *RAMPS, MODE],
               outputs=[("InGear", "BOOL"), *MOVING])

    def make(self):
        self.v_master.join()
        return self.v_slave.join().submit(Gear(self.v_master, self.v_mastervaluesource, self.v_rationumerator,
                                               self.v_ratiodenominator, **self.ramps()), self.v_buffermode)


class MC_GearOut(_Execute):
    SIG = dict(inputs=[("Slave", "AXIS_REF"), ("Execute", "BOOL")], outputs=[("Done", "BOOL"), ("Busy", "BOOL"), *ERR])
    leaves = Gear

    def make(self):
        ax = self.v_slave.join()
        if not isinstance(ax.active, self.leaves):
            return Result(ax.note(E_NOT_SYNC))
        c = ax.submit(Velocity(ax.v))               # the slave keeps its velocity
        return Result(c.error)


class MC_CamTableSelect(_Execute):
    SIG = dict(inputs=[("Master", "AXIS_REF"), ("Slave", "AXIS_REF"), ("CamTable", "MC_CAM_REF"), ("Execute", "BOOL"),
                       ("Periodic", "BOOL"), ("MasterAbsolute", "BOOL"), ("SlaveAbsolute", "BOOL")],
               outputs=[("Done", "BOOL"), ("Busy", "BOOL"), *ERR, ("CamTableID", "UINT")])
    ident = 0

    def make(self):
        table = CamTable(self.v_camtable, self.v_periodic, self.v_masterabsolute, self.v_slaveabsolute)
        if not table.valid:
            return Result(E_CAM_TABLE)
        cams = self._rt.cams
        if self.ident:                              # the same block uses its number again
            cams[self.ident - 1] = table
        else:
            cams.append(table)
            self.ident = len(cams)
        return Result()

    def show(self):
        super().show()
        self.v_camtableid = self.ident


class MC_CamIn(_Execute):
    HAS_ACTIVE = True
    main = "v_insync"
    start = {"MasterScaling": 1.0, "SlaveScaling": 1.0}
    SIG = dict(inputs=[("Master", "AXIS_REF"), ("Slave", "AXIS_REF"), ("Execute", "BOOL"), ("MasterOffset", "LREAL"),
                       ("SlaveOffset", "LREAL"), ("MasterScaling", "LREAL"), ("SlaveScaling", "LREAL"),
                       ("StartMode", "MC_START_MODE"), ("MasterValueSource", "MC_SOURCE"), ("CamTableID", "UINT"), MODE],
               outputs=[("InSync", "BOOL"), *MOVING, ("EndOfProfile", "BOOL")])

    def make(self):
        self.v_master.join()
        return self.v_slave.join().submit(
            Cam(self.v_camtableid, self.v_startmode, self.v_masteroffset, self.v_slaveoffset, self.v_masterscaling,
                self.v_slavescaling, self.v_master, self.v_mastervaluesource), self.v_buffermode)

    def show(self):
        super().show()
        self.v_endofprofile = self.v_active and self.cmd.end_of_profile


class MC_CamOut(MC_GearOut):
    leaves = Cam


class _Enable(_MC):
    """Works while Enable is TRUE."""
    def _body(self):
        for n in self._outputs:
            setattr(self, n, 0.0 if self._types[n] == "LREAL" else 0 if self._types[n] == "WORD" else False)
        if self.v_enable:
            self.v_busy = True
            self.work(self.v_axis.join())


class MC_SetOverride(_Enable):
    start = {"VelFactor": 1.0}
    SIG = dict(inputs=[("Axis", "AXIS_REF"), ("Enable", "BOOL"), ("VelFactor", "LREAL")],
               outputs=[("Enabled", "BOOL"), ("Busy", "BOOL"), *ERR])

    def work(self, ax):
        if 0 <= self.v_velfactor <= 1:
            ax.set_override(self.v_velfactor)
            self.v_enabled = True
        else:
            self.v_busy, self.v_error, self.v_errorid = False, True, ax.note(E_PARAMETER)


def _reader(outputs):
    return dict(inputs=[("Axis", "AXIS_REF"), ("Enable", "BOOL")],
                outputs=[("Valid", "BOOL"), ("Busy", "BOOL"), *ERR, *outputs])


class MC_ReadActualPosition(_Enable):
    SIG = _reader([("Position", "LREAL")])

    def work(self, ax):
        self.v_valid, self.v_position = True, ax.v_actualposition


class MC_ReadActualVelocity(_Enable):
    SIG = _reader([("Velocity", "LREAL")])

    def work(self, ax):
        self.v_valid, self.v_velocity = True, ax.v_actualvelocity


class MC_ReadAxisError(_Enable):
    SIG = _reader([("AxisErrorID", "WORD")])

    def work(self, ax):
        self.v_valid, self.v_axiserrorid = True, ax.v_axiserrorid


class MC_ReadStatus(_Enable):
    SIG = _reader([(n, "BOOL") for n in ("ErrorStop", "Disabled", "Stopping", "Homing", "Standstill", "DiscreteMotion",
                                        "ContinuousMotion", "SynchronizedMotion")])

    def work(self, ax):
        self.v_valid = True
        setattr(self, pyname(ENUMS["MC_AXIS_STATE"][ax.state]), True)


TYPES = ("AXIS_REF", "MC_CAM_REF")      # must be passed in every call, like VAR_IN_OUT
BLOCKS = [AXIS_REF, MC_CAM_REF, MC_Power, MC_Reset, MC_Home, MC_Stop, MC_Halt, MC_MoveAbsolute, MC_MoveRelative,
          MC_MoveAdditive, MC_MoveVelocity, MC_SetPosition, MC_SetOverride, MC_ReadStatus, MC_ReadActualPosition,
          MC_ReadActualVelocity, MC_ReadAxisError, MC_GearIn, MC_GearOut, MC_CamTableSelect, MC_CamIn, MC_CamOut]
for _cls in BLOCKS:
    library.register(_cls.__name__, _cls.SIG, _cls)

"""Motion profiles: the time course of position, velocity and acceleration within given limits.

A profile is a list of segments (duration, acceleration at the start, jerk). Jerk limit 0 means "no jerk
limit": the acceleration then changes in steps (trapezoidal velocity).
"""
import math



def _change(v0, a0, v1, acc, jerk):
    """Segments that bring the velocity from v0 (acceleration a0) to v1 with acceleration 0 at the end."""
    if not jerk:
        dv = v1 - v0
        return [(abs(dv) / acc, math.copysign(acc, dv), 0.0)] if dv else []
    segs = []
    if abs(a0) > acc:                               # left over from a command with a higher limit
        t, j = (abs(a0) - acc) / jerk, -math.copysign(jerk, a0)
        segs.append((t, a0, j))
        v0 += a0 * t + j * t * t / 2
        a0 = math.copysign(acc, a0)
    vs = v0 + a0 * abs(a0) / (2 * jerk)             # velocity reached by just taking the acceleration away
    if abs(v1 - vs) < 1e-12:
        if a0:
            segs.append((abs(a0) / jerk, a0, -math.copysign(jerk, a0)))
        return segs
    d = 1.0 if v1 > vs else -1.0
    s, dv = d * a0, d * (v1 - v0)
    peak = min(acc, math.sqrt(max(0.0, jerk * dv + s * s / 2)))
    hold = (dv - (2 * peak * peak - s * s) / (2 * jerk)) / peak if peak > 0 else 0.0
    segs.append((max(0.0, (peak - s) / jerk), a0, d * jerk))
    if hold > 0:
        segs.append((hold, d * peak, 0.0))
    segs.append((peak / jerk, d * peak, -d * jerk))
    return segs


def ramp(v0, a0, v1, acc, dec, jerk):
    """Like _change, with separate limits for speeding up and slowing down."""
    if v0 * v1 < 0:
        return _change(v0, a0, 0.0, dec, jerk) + _change(0.0, 0.0, v1, acc, jerk)
    return _change(v0, a0, v1, acc if abs(v1) >= abs(v0) else dec, jerk)


def travel(v, segs):
    """Distance covered by the segments."""
    p = 0.0
    for t, a, j in segs:
        p += v * t + a * t * t / 2 + j * t ** 3 / 6
        v += a * t + j * t * t / 2
    return p


def move(dist, v0, a0, v_end, vmax, acc, dec, jerk):
    """Segments that cover dist, pass its end with v_end and never exceed vmax. None if vmax is 0."""
    if vmax <= 0:
        return None

    def build(u):
        first, last = ramp(v0, a0, u, acc, dec, jerk), ramp(u, 0.0, v_end, acc, dec, jerk)
        return first, last, travel(v0, first) + travel(u, last)

    u = vmax
    first, last, d = build(u)
    if d > dist:
        u = -vmax
        first, last, d = build(u)
        if d < dist:                                # the peak velocity lies in between: bisection
            lo, hi = -vmax, vmax
            for _ in range(200):
                mid = (lo + hi) / 2
                if mid in (lo, hi):
                    break
                if build(mid)[2] <= dist:
                    lo = mid
                else:
                    hi = mid
            u = lo if lo > 0 else hi if hi < 0 else 0.0
            first, last, d = build(u)
    rest = dist - d
    cruise = [(rest / u, 0.0, 0.0)] if u and rest / u > 0 else []
    return first + cruise + last


def reachable(dist, v0, a0, v_end, acc, dec, jerk):
    """v_end, reduced to what can be reached within dist without running up first."""
    def fits(v):
        d = travel(v0, ramp(v0, a0, v, acc, dec, jerk))
        return d <= dist if dist > 0 else d >= dist
    if v_end * dist <= 0:
        return 0.0
    if fits(v_end):
        return v_end
    lo, hi = 0.0, v_end
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    return lo


class Profile:
    """Segments with a start position and velocity, evaluated at any time after the start."""

    def __init__(self, p, v, segs):
        self.nodes, self.total = [], 0.0
        for t, a, j in segs:
            if t <= 0:
                continue
            self.nodes.append((self.total, t, p, v, a, j))
            p += v * t + a * t * t / 2 + j * t ** 3 / 6
            v += a * t + j * t * t / 2
            self.total += t
        self.end = (p, v)

    def at(self, time):
        if time < self.total:
            for t0, dur, p, v, a, j in self.nodes:
                t = time - t0
                if t < dur:
                    return p + v * t + a * t * t / 2 + j * t ** 3 / 6, v + a * t + j * t * t / 2, a + j * t
        p, v = self.end
        return p + v * max(0.0, time - self.total), v, 0.0

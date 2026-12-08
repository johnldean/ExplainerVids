"""Easing curves, interpolation helpers, and animation timing utilities."""

from __future__ import annotations

import math
from typing import Callable

EaseFn = Callable[[float], float]


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    """Clamp x into [lo, hi]."""
    if x < lo:
        return lo
    if x > hi:
        return hi
    return float(x)


def lerp(a: float, b: float, t: float) -> float:
    """Linearly interpolate between a and b."""
    return a + (b - a) * float(t)


def inv_lerp(a: float, b: float, x: float) -> float:
    """Return normalized position of x within [a, b], clamped to [0, 1]."""
    span = b - a
    if abs(span) < 1e-12:
        return 1.0 if x >= b else 0.0
    return clamp((x - a) / span)


def remap(
    x: float,
    in_min: float,
    in_max: float,
    out_min: float,
    out_max: float,
    ease: EaseFn | None = None,
) -> float:
    """Remap x from [in_min, in_max] to [out_min, out_max], optionally applying an ease."""
    u = inv_lerp(in_min, in_max, x)
    if ease is not None:
        u = ease(u)
    return lerp(out_min, out_max, u)


def linear(t: float) -> float:
    return clamp(t)


def ease_in_quad(t: float) -> float:
    t = clamp(t)
    return t * t


def ease_out_quad(t: float) -> float:
    t = clamp(t)
    return 1.0 - (1.0 - t) * (1.0 - t)


def ease_in_out_quad(t: float) -> float:
    t = clamp(t)
    if t < 0.5:
        return 2.0 * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 2) * 0.5


def ease_in_cubic(t: float) -> float:
    t = clamp(t)
    return t * t * t


def ease_out_cubic(t: float) -> float:
    t = clamp(t)
    inv = 1.0 - t
    return 1.0 - inv * inv * inv


def ease_in_out_cubic(t: float) -> float:
    t = clamp(t)
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 3) * 0.5


def ease_in_quart(t: float) -> float:
    t = clamp(t)
    return t ** 4


def ease_out_quart(t: float) -> float:
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 4


def ease_in_out_quart(t: float) -> float:
    t = clamp(t)
    if t < 0.5:
        return 8.0 * (t ** 4)
    return 1.0 - ((-2.0 * t + 2.0) ** 4) * 0.5


def ease_in_quint(t: float) -> float:
    t = clamp(t)
    return t ** 5


def ease_out_quint(t: float) -> float:
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 5


def ease_in_out_quint(t: float) -> float:
    t = clamp(t)
    if t < 0.5:
        return 16.0 * (t ** 5)
    return 1.0 - ((-2.0 * t + 2.0) ** 5) * 0.5


def ease_in_sine(t: float) -> float:
    t = clamp(t)
    return 1.0 - math.cos((t * math.pi) * 0.5)


def ease_out_sine(t: float) -> float:
    t = clamp(t)
    return math.sin((t * math.pi) * 0.5)


def ease_in_out_sine(t: float) -> float:
    t = clamp(t)
    return -(math.cos(math.pi * t) - 1.0) * 0.5


def ease_in_expo(t: float) -> float:
    t = clamp(t)
    return 0.0 if t <= 0.0 else 2.0 ** (10.0 * t - 10.0)


def ease_out_expo(t: float) -> float:
    t = clamp(t)
    return 1.0 if t >= 1.0 else 1.0 - 2.0 ** (-10.0 * t)


def ease_in_out_expo(t: float) -> float:
    t = clamp(t)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    if t < 0.5:
        return (2.0 ** (20.0 * t - 10.0)) * 0.5
    return (2.0 - 2.0 ** (-20.0 * t + 10.0)) * 0.5


def ease_in_back(t: float, overshoot: float = 1.70158) -> float:
    t = clamp(t)
    c3 = overshoot + 1.0
    return c3 * t * t * t - overshoot * t * t


def ease_out_back(t: float, overshoot: float = 1.70158) -> float:
    t = clamp(t)
    c3 = overshoot + 1.0
    u = t - 1.0
    return 1.0 + c3 * u * u * u + overshoot * u * u


def ease_in_out_back(t: float, overshoot: float = 1.70158) -> float:
    t = clamp(t)
    c2 = overshoot * 1.525
    if t < 0.5:
        return ((2.0 * t) ** 2 * ((c2 + 1.0) * 2.0 * t - c2)) * 0.5
    u = 2.0 * t - 2.0
    return (u * u * ((c2 + 1.0) * u + c2) + 2.0) * 0.5


def ease_out_elastic(t: float) -> float:
    t = clamp(t)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    c4 = (2.0 * math.pi) / 3.0
    return 2.0 ** (-10.0 * t) * math.sin((t * 10.0 - 0.75) * c4) + 1.0


def spring(t: float, stiffness: float = 180.0, damping: float = 18.0) -> float:
    """Critically/under-damped spring curve over normalized t in [0, 1]."""
    t = clamp(t)
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0
    omega = math.sqrt(max(1.0, stiffness))
    zeta = max(0.1, damping / (2.0 * omega))
    if zeta < 1.0:
        wd = omega * math.sqrt(1.0 - zeta * zeta)
        env = math.exp(-zeta * omega * t)
        val = 1.0 - env * (math.cos(wd * t) + (zeta * omega / wd) * math.sin(wd * t))
        end_env = math.exp(-zeta * omega)
        end_val = 1.0 - end_env * (math.cos(wd) + (zeta * omega / wd) * math.sin(wd))
    else:
        env = math.exp(-omega * t)
        val = 1.0 - env * (1.0 + omega * t)
        end_val = 1.0 - math.exp(-omega) * (1.0 + omega)
    return val / end_val if abs(end_val) > 1e-6 else val


def smoothstep(edge0: float, edge1: float, x: float) -> float:
    u = inv_lerp(edge0, edge1, x)
    return u * u * (3.0 - 2.0 * u)


def window(t: float, start: float, dur: float, ease: EaseFn = ease_out_cubic) -> float:
    """Normalized eased progress in [0, 1] for an animation starting at `start` over `dur` seconds."""
    if dur <= 1e-9:
        return 1.0 if t >= start else 0.0
    return ease(clamp((t - start) / dur))


def stagger(
    t: float,
    start: float,
    index: int,
    step: float = 0.08,
    dur: float = 0.45,
    ease: EaseFn = ease_out_cubic,
) -> float:
    """Staggered entrance progress for item `index` starting at `start + index * step`."""
    return window(t, start + index * step, dur, ease=ease)


def pulse(t: float, period: float = 2.0, phase: float = 0.0) -> float:
    """Smooth oscillating value in [0, 1]."""
    if period <= 1e-9:
        return 0.5
    return 0.5 + 0.5 * math.sin((2.0 * math.pi * t / period) + phase)

"""Round instrument dials: face, coloured range arcs, major and minor ticks, numerals, and one or more needles."""

from __future__ import annotations

import math
from typing import Callable, Sequence

import skia

from explainervids.core.easing import clamp
from explainervids.core.layout import BBoxCollector, Rect
from explainervids.theme import DEFAULT_THEME, Theme, make_font, parse_hex


def dial_angle(value: float, vmin: float, vmax: float, start: float = 0.0, sweep: float = 360.0) -> float:
    """Needle angle in degrees clockwise from 12 o'clock. A full 360 degree dial wraps (altimeter hands)."""
    f = (value - vmin) / (vmax - vmin)
    if abs(sweep) >= 359.99:
        f %= 1.0
    else:
        f = clamp(f)
    return start + f * sweep


def _pt(cx: float, cy: float, deg: float, rad: float) -> tuple[float, float]:
    a = math.radians(deg)
    return cx + math.sin(a) * rad, cy - math.cos(a) * rad


def draw_dial(
    canvas: skia.Canvas,
    cx: float,
    cy: float,
    r: float,
    vmin: float,
    vmax: float,
    needles: Sequence[tuple[float, float, float] | tuple[float, float, float, str]] = (),
    start: float = 0.0,
    sweep: float = 360.0,
    major: float | None = None,
    minor: float | None = None,
    numerals: float | None = None,
    numeral_fmt: Callable[[float], str] = lambda v: f"{v:g}",
    arcs: Sequence[tuple[float, float, str]] = (),
    caption: str | None = None,
    numeral_size: float = 30.0,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "dial",
) -> Rect:
    """Draw an instrument dial centred at (cx, cy) with radius r.

    Scale: `vmin`..`vmax` over `sweep` degrees clockwise from `start` (degrees from 12 o'clock); ticks every
    `major` / `minor` units, numerals every `numerals` units. `arcs` = [(lo, hi, color)] range bands (an
    airspeed indicator's white, green, yellow arcs). `needles` = [(value, length as a fraction of r, width)]
    or with a fourth colour item; an altimeter is a 0..1000 dial with three needles fed value, value/10,
    value/100. Numerals stay at or above 30 px, so give small dials fewer numerals rather than smaller ones.
    """
    a = clamp(alpha)
    box = Rect(cx - r, cy - r, 2 * r, 2 * r)
    if a <= 0.002:
        return box

    def ang(v: float) -> float:
        return dial_angle(v, vmin, vmax, start, sweep)

    canvas.drawCircle(cx, cy, r, skia.Paint(Color=parse_hex(theme.surface_code, a), AntiAlias=True))
    canvas.drawCircle(cx, cy, r, skia.Paint(Color=parse_hex(theme.border_hi, a), StrokeWidth=max(3.0, r * 0.03),
                                            AntiAlias=True, Style=skia.Paint.kStroke_Style))

    # Range arcs run along the rim, outside the ticks, like an airspeed indicator's coloured arcs.
    band_w = r * 0.055
    band_r = r * 0.93
    oval = skia.Rect.MakeLTRB(cx - band_r, cy - band_r, cx + band_r, cy + band_r)
    for lo, hi, col in arcs:
        a0, a1 = ang(lo), ang(hi)
        p = skia.Paint(Color=parse_hex(col, a), StrokeWidth=band_w, AntiAlias=True, Style=skia.Paint.kStroke_Style)
        # Skia angles: degrees clockwise from 3 o'clock.
        canvas.drawArc(oval, a0 - 90.0, a1 - a0, False, p)

    def ticks(step: float | None, length: float, width: float) -> None:
        if not step:
            return
        p = skia.Paint(Color=parse_hex(theme.text, a), StrokeWidth=width, AntiAlias=True, Style=skia.Paint.kStroke_Style)
        n = int(round((vmax - vmin) / step))
        last = n - 1 if abs(sweep) >= 359.99 else n
        for i in range(last + 1):
            d = ang(vmin + i * step)
            x0, y0 = _pt(cx, cy, d, r * 0.89)
            x1, y1 = _pt(cx, cy, d, r * (0.89 - length))
            canvas.drawLine(x0, y0, x1, y1, p)

    ticks(minor, 0.06, max(1.5, r * 0.012))
    ticks(major, 0.13, max(2.5, r * 0.022))

    if numerals:
        font = make_font(numeral_size, weight="semibold")
        m = font.getMetrics()
        paint = skia.Paint(Color=parse_hex(theme.text, a), AntiAlias=True)
        n = int(round((vmax - vmin) / numerals))
        last = n - 1 if abs(sweep) >= 359.99 else n
        for i in range(last + 1):
            v = vmin + i * numerals
            s = numeral_fmt(v)
            tx, ty = _pt(cx, cy, ang(v), r * 0.62)
            w = float(font.measureText(s))
            canvas.drawString(s, tx - w / 2, ty - (m.fAscent + m.fDescent) / 2, font, paint)
            if bboxes is not None:
                bboxes.record(f"{label}:n", Rect(tx - w / 2, ty - numeral_size * 0.6, w, numeral_size * 1.2), kind="text",
                              font_size=numeral_size, check_overlap=False)  # fmt: skip

    if caption:
        font = make_font(30, weight="semibold")
        w = float(font.measureText(caption))
        canvas.drawString(caption, cx - w / 2, cy + r * 0.36 + 15, font, skia.Paint(Color=parse_hex(theme.text_muted, a),
                                                                                  AntiAlias=True))
        if bboxes is not None:
            bboxes.record(f"{label}:caption", Rect(cx - w / 2, cy + r * 0.36 - 15, w, 37), kind="text", font_size=30,
                          check_overlap=False)  # fmt: skip

    for nd in needles:
        value, length, width = float(nd[0]), float(nd[1]), float(nd[2])
        col = nd[3] if len(nd) > 3 else theme.text  # type: ignore[misc]
        d = ang(value)
        tip = _pt(cx, cy, d, r * length)
        tail = _pt(cx, cy, d + 180.0, r * 0.12)
        side_l = _pt(cx, cy, d - 90.0, width / 2)
        side_r = _pt(cx, cy, d + 90.0, width / 2)
        path = skia.Path()
        path.moveTo(*tail)
        path.lineTo(side_l[0] + (tail[0] - cx), side_l[1] + (tail[1] - cy))
        path.lineTo(side_l[0], side_l[1])
        path.lineTo(*tip)
        path.lineTo(side_r[0], side_r[1])
        path.lineTo(side_r[0] + (tail[0] - cx), side_r[1] + (tail[1] - cy))
        path.close()
        canvas.drawPath(path, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
    if needles:
        canvas.drawCircle(cx, cy, max(6.0, r * 0.06), skia.Paint(Color=parse_hex(theme.border_hi, a), AntiAlias=True))
    if bboxes is not None:
        bboxes.record(label, box, kind="shape", check_overlap=False)
    return box

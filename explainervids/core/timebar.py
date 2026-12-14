"""Top chapter progress timebar renderer."""

from __future__ import annotations

import skia

from explainervids.core.easing import clamp
from explainervids.theme import (
    DEFAULT_THEME,
    MIN_TIMEBAR_FONT_PX,
    TIMEBAR_H,
    WIDTH,
    Theme,
    make_font,
    parse_hex,
)

_RAIL_LEFT = 48.0
_RAIL_RIGHT = float(WIDTH) - 48.0
_RAIL_W = _RAIL_RIGHT - _RAIL_LEFT


def _truncate_to_width(text: str, font: skia.Font, max_w: float) -> str:
    if max_w <= 12.0:
        return ""
    if font.measureText(text) <= max_w:
        return text
    ell = "…"
    ell_w = font.measureText(ell)
    if ell_w > max_w:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measureText(text[:mid]) + ell_w <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ell if lo > 0 else ""


def timebar_state(timeline: dict, global_t: float, subpixel: int = 8) -> tuple:
    """What the bar shows at `global_t`: playhead x (to 1/`subpixel` px), active chapter, and stop states.

    Frames with equal state draw identical bars, so a strip renderer can reuse the previous strip.
    """
    total_dur = max(1e-6, float(timeline.get("duration", 1.0)))
    t = clamp(global_t, 0.0, total_dur)
    x = round(clamp(t / total_dur) * _RAIL_W * subpixel)
    active = -1
    for i, ch in enumerate(timeline.get("chapters") or []):
        if float(ch.get("start", 0.0)) <= t < float(ch.get("end", total_dur)):
            active = i
            break
    stops = tuple(
        2 if t >= float(st["end"]) else (1 if float(st["start"]) <= t else 0) for st in timeline.get("stops") or []
    )
    return (x, active, stops)


def draw_timebar(
    canvas: skia.Canvas,
    timeline: dict,
    global_t: float,
    theme: Theme = DEFAULT_THEME,
) -> None:
    """Render the top chapter bar: one labelled segment per chapter, an amber marker per question stop, and the playhead."""
    bar_rect = skia.Rect.MakeXYWH(0.0, 0.0, float(WIDTH), float(TIMEBAR_H))

    # Opaque warm-neutral backing so partial clip-redraws of 0..TIMEBAR_H are idempotent.
    bg_paint = skia.Paint(Color=parse_hex(theme.bg, 1.0), AntiAlias=True)
    canvas.drawRect(bar_rect, bg_paint)

    # Bottom hairline separator
    hair_paint = skia.Paint(Color=parse_hex(theme.border, 0.90), StrokeWidth=1.0, AntiAlias=True)
    canvas.drawLine(0.0, float(TIMEBAR_H) - 0.5, float(WIDTH), float(TIMEBAR_H) - 0.5, hair_paint)

    total_dur = max(1e-6, float(timeline.get("duration", 1.0)))
    t_clamped = clamp(global_t, 0.0, total_dur)
    frac = clamp(t_clamped / total_dur)
    playhead_x = _RAIL_LEFT + frac * _RAIL_W

    chapters = timeline.get("chapters") or []
    font_active = make_font(MIN_TIMEBAR_FONT_PX, kind="sans", weight="semibold")
    font_idle = make_font(MIN_TIMEBAR_FONT_PX, kind="sans", weight="regular")
    metrics = font_active.getMetrics()
    text_baseline_y = 22.0 - (metrics.fAscent + metrics.fDescent) * 0.5

    rail_y = float(TIMEBAR_H) - 17.0
    rail_h = 3.0
    stops = timeline.get("stops") or []

    # Determine active chapter index
    active_idx = -1
    for i, ch in enumerate(chapters):
        c_start = float(ch.get("start", 0.0))
        c_end = float(ch.get("end", total_dur))
        if c_start <= t_clamped < c_end:
            active_idx = i
            break
    if active_idx == -1 and chapters:
        active_idx = len(chapters) - 1 if t_clamped >= float(chapters[-1].get("start", 0.0)) else 0

    # Draw proportional chapter segments and labels
    for i, ch in enumerate(chapters):
        c_start = clamp(float(ch.get("start", 0.0)) / total_dur)
        c_end = clamp(float(ch.get("end", total_dur)) / total_dur)
        x0 = _RAIL_LEFT + c_start * _RAIL_W
        x1 = _RAIL_LEFT + c_end * _RAIL_W
        seg_w = max(0.0, x1 - x0)

        is_active = i == active_idx
        is_past = i < active_idx

        # Subtle warm surface tint behind active chapter
        if is_active and seg_w > 4.0:
            wash = skia.Paint(Color=parse_hex(theme.surface_hi, 0.55), AntiAlias=True)
            canvas.drawRect(skia.Rect.MakeXYWH(x0, 0.0, seg_w, float(TIMEBAR_H) - 1.0), wash)

        # Chapter divider tick (except first)
        if i > 0:
            div_paint = skia.Paint(Color=parse_hex(theme.border_hi, 0.55), StrokeWidth=1.5, AntiAlias=True)
            canvas.drawLine(x0, 12.0, x0, float(TIMEBAR_H) - 18.0, div_paint)

        # Label: "3 En route", falling back to the number alone, never a truncated name
        title = str(ch.get("title", f"Part {ch.get('index', i + 1)}"))
        num = ch.get("number")
        font = font_active if is_active else font_idle
        avail_w = seg_w - 12.0
        label = ""
        for cand in ([f"{num} {title}", str(num)] if num else [title, title[:1]]):
            if font.measureText(cand) <= avail_w:
                label = cand
                break
        if label:
            if is_active:
                col = parse_hex(theme.text, 1.0)
            elif is_past:
                col = parse_hex(theme.text_muted, 0.92)
            else:
                col = parse_hex(theme.text_dim, 0.85)
            txt_w = font.measureText(label)
            tx = x0 + max(6.0, (seg_w - txt_w) * 0.5)
            txt_paint = skia.Paint(Color=col, AntiAlias=True)
            canvas.drawString(label, tx, text_baseline_y, font, txt_paint)

            # Subtle active underline accent just beneath chapter label
            if is_active:
                bar_w = min(seg_w - 16.0, txt_w + 12.0)
                bx = x0 + (seg_w - bar_w) * 0.5
                accent_p = skia.Paint(Color=parse_hex(theme.blue, 0.85), AntiAlias=True)
                canvas.drawRoundRect(
                    skia.Rect.MakeXYWH(bx, 34.0, max(0.0, bar_w), 2.5),
                    1.25,
                    1.25,
                    accent_p,
                )

    # Progress track background (slim neutral rail)
    track_rect = skia.Rect.MakeXYWH(_RAIL_LEFT, rail_y - rail_h * 0.5, _RAIL_W, rail_h)
    track_paint = skia.Paint(Color=parse_hex(theme.selection, 0.90), AntiAlias=True)
    canvas.drawRoundRect(track_rect, rail_h * 0.5, rail_h * 0.5, track_paint)

    # Progress elapsed fill
    elapsed_w = max(0.0, playhead_x - _RAIL_LEFT)
    if elapsed_w > 0.5:
        fill_rect = skia.Rect.MakeXYWH(_RAIL_LEFT, rail_y - rail_h * 0.5, elapsed_w, rail_h)
        fill_paint = skia.Paint(Color=parse_hex(theme.sky, 0.95), AntiAlias=True)
        canvas.drawRoundRect(fill_rect, rail_h * 0.5, rail_h * 0.5, fill_paint)

    # Question stops: amber markers on the rail, filled once passed, outlined ahead
    amber = theme.amber
    for st in stops:
        sx0 = _RAIL_LEFT + clamp(float(st["start"]) / total_dur) * _RAIL_W
        sx1 = _RAIL_LEFT + clamp(float(st["end"]) / total_dur) * _RAIL_W
        if sx1 - sx0 < 12.0:
            mid = (sx0 + sx1) * 0.5
            sx0, sx1 = mid - 6.0, mid + 6.0
        r = skia.Rect.MakeLTRB(sx0, rail_y - 10.0, sx1, rail_y + 10.0)
        done = t_clamped >= float(st["end"])
        inside = float(st["start"]) <= t_clamped < float(st["end"])
        fill = skia.Paint(Color=parse_hex(amber, 0.95 if (done or inside) else 0.22), AntiAlias=True)
        canvas.drawRoundRect(r, 4.0, 4.0, fill)
        edge = skia.Paint(Color=parse_hex(theme.text if inside else amber, 1.0), StrokeWidth=2.0 if inside else 1.5,
                          Style=skia.Paint.kStroke_Style, AntiAlias=True)
        canvas.drawRoundRect(r, 4.0, 4.0, edge)

    # Slim 3px vertical playhead + crisp Sky marker
    cursor_paint = skia.Paint(Color=parse_hex(theme.sky, 0.85), StrokeWidth=3.0, AntiAlias=True)
    canvas.drawLine(playhead_x, rail_y - 14.0, playhead_x, rail_y + 14.0, cursor_paint)

    glow_paint = skia.Paint(Color=parse_hex(theme.sky, 0.55), AntiAlias=True)
    glow_paint.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 5.0))
    canvas.drawCircle(playhead_x, rail_y, 6.5, glow_paint)

    ring_paint = skia.Paint(Color=parse_hex(theme.sky, 1.0), AntiAlias=True)
    canvas.drawCircle(playhead_x, rail_y, 4.5, ring_paint)

    core_paint = skia.Paint(Color=parse_hex(theme.text, 1.0), AntiAlias=True)
    canvas.drawCircle(playhead_x, rail_y, 2.0, core_paint)

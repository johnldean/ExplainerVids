"""Typography, wrapping, titles, and color-coded mathematical equations."""

from __future__ import annotations

import re
from typing import Sequence

import skia

from explainervids.core.easing import clamp, ease_out_cubic
from explainervids.core.layout import BBoxCollector, BBoxRecord, Rect
from explainervids.theme import (
    DEFAULT_THEME,
    SAFE_LEFT,
    SAFE_TOP,
    SAFE_W,
    Theme,
    make_font,
    parse_hex,
)


def measure_text(
    text: str,
    size: float = 34.0,
    kind: str = "sans",
    weight: str = "regular",
    italic: bool = False,
) -> tuple[float, float]:
    """Return `(width, height)` in pixels for a single or multi-line string."""
    font = make_font(size, kind=kind, weight=weight, italic=italic)
    metrics = font.getMetrics()
    single_h = float(metrics.fDescent - metrics.fAscent)
    lines = text.splitlines() or [""]
    max_w = max((float(font.measureText(line)) for line in lines), default=0.0)
    if len(lines) == 1:
        return (max_w, single_h)
    step = float(size) * 1.35
    total_h = single_h + step * (len(lines) - 1)
    return (max_w, total_h)


def wrap_text(
    text: str,
    max_width: float,
    size: float = 34.0,
    kind: str = "sans",
    weight: str = "regular",
    italic: bool = False,
) -> list[str]:
    """Wrap `text` to fit within `max_width` pixels using exact Skia font metrics."""
    if not text:
        return []
    font = make_font(size, kind=kind, weight=weight, italic=italic)
    limit = max(20.0, float(max_width))
    out: list[str] = []

    for para in text.split("\n"):
        if not para.strip():
            out.append("")
            continue
        words = para.split(" ")
        cur = ""
        for word in words:
            if not word:
                continue
            cand = word if not cur else f"{cur} {word}"
            if font.measureText(cand) <= limit:
                cur = cand
                continue
            if cur:
                out.append(cur)
                cur = ""
            # Handle single token wider than limit
            if font.measureText(word) <= limit:
                cur = word
            else:
                chunk = ""
                for ch in word:
                    if chunk and font.measureText(chunk + ch) > limit:
                        out.append(chunk)
                        chunk = ch
                    else:
                        chunk += ch
                cur = chunk
        if cur:
            out.append(cur)
    return out


def draw_text(
    canvas: skia.Canvas,
    text: str,
    x: float | None = None,
    y: float | None = None,
    rect: Rect | None = None,
    size: float = 34.0,
    kind: str = "sans",
    weight: str = "regular",
    italic: bool = False,
    color: str | int | None = None,
    align: str = "left",
    valign: str = "top",
    max_width: float | None = None,
    line_height: float = 1.35,
    alpha: float = 1.0,
    shadow: bool = False,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str | None = None,
    group: str | None = None,
    essential: bool = True,
    check_overlap: bool = True,
) -> Rect:
    """Draw anti-aliased single- or multi-line text with alignment, wrapping, and bbox tracking."""
    a = clamp(alpha)
    if a <= 0.001 or not text:
        bx = rect.x if rect is not None else float(x or 0.0)
        by = rect.y if rect is not None else float(y or 0.0)
        return Rect(bx, by, 0.0, 0.0)

    font = make_font(size, kind=kind, weight=weight, italic=italic)
    metrics = font.getMetrics()
    ascent = float(-metrics.fAscent)
    descent = float(metrics.fDescent)
    glyph_h = ascent + descent
    step = float(size) * float(line_height)

    wrap_w = max_width
    if rect is not None and wrap_w is None:
        wrap_w = rect.w

    lines = wrap_text(text, wrap_w, size=size, kind=kind, weight=weight, italic=italic) if wrap_w else text.split("\n")
    if not lines:
        bx = rect.x if rect is not None else float(x or 0.0)
        by = rect.y if rect is not None else float(y or 0.0)
        return Rect(bx, by, 0.0, 0.0)

    widths = [float(font.measureText(ln)) for ln in lines]
    block_w = max(widths, default=0.0)
    block_h = glyph_h + step * max(0, len(lines) - 1)

    if rect is not None:
        anchor_x = rect.x
        anchor_w = rect.w
        if valign == "middle" or valign == "center":
            top_y = rect.y + (rect.h - block_h) * 0.5
        elif valign == "bottom":
            top_y = rect.bottom - block_h
        else:
            top_y = rect.y
    else:
        anchor_x = float(x or 0.0)
        anchor_w = wrap_w if wrap_w is not None else block_w
        if valign == "middle" or valign == "center":
            top_y = float(y or 0.0) - block_h * 0.5
        elif valign == "bottom":
            top_y = float(y or 0.0) - block_h
        else:
            top_y = float(y or 0.0)

    fill_col = parse_hex(color if color is not None else theme.text, a)
    paint = skia.Paint(Color=fill_col, AntiAlias=True)
    if shadow:
        paint.setImageFilter(
            skia.ImageFilters.DropShadow(0.0, 2.0, 4.0, 4.0, parse_hex("#000000", 0.55 * a))
        )

    min_x = float("inf")
    max_x = float("-inf")
    for idx, (ln, lw) in enumerate(zip(lines, widths)):
        if align == "center":
            if rect is not None or wrap_w is not None:
                lx = anchor_x + (anchor_w - lw) * 0.5
            else:
                lx = anchor_x - lw * 0.5
        elif align == "right":
            if rect is not None or wrap_w is not None:
                lx = anchor_x + anchor_w - lw
            else:
                lx = anchor_x - lw
        else:
            lx = anchor_x

        baseline = top_y + ascent + idx * step
        canvas.drawString(ln, lx, baseline, font, paint)
        if lw > 0.0:
            min_x = min(min_x, lx)
            max_x = max(max_x, lx + lw)

    if min_x == float("inf"):
        min_x = anchor_x
        max_x = anchor_x
    out_rect = Rect(min_x, top_y, max(0.0, max_x - min_x), block_h)

    if bboxes is not None and out_rect.w > 0.0 and out_rect.h > 0.0:
        bboxes.add(
            BBoxRecord(
                label=label or f"text:{text[:24]}",
                rect=out_rect,
                kind="text",
                font_size=float(size),
                group=group,
                check_overlap=check_overlap,
                essential=essential,
            )
        )
    return out_rect


def draw_title(
    canvas: skia.Canvas,
    text: str,
    subtitle: str | None = None,
    eyebrow: str | None = None,
    x: float = SAFE_LEFT,
    y: float = SAFE_TOP + 6.0,
    max_width: float = SAFE_W,
    size: float = 52.0,
    subtitle_size: float = 31.0,
    align: str = "left",
    color: str | int | None = None,
    subtitle_color: str | int | None = None,
    accent_bar: bool = False,
    accent_color: str | int | None = None,
    alpha: float = 1.0,
    progress: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "title",
    group: str | None = None,
) -> Rect:
    """Draw an editorial scene title with optional uppercase Mono eyebrow, subtitle, and lift-in."""
    p = clamp(progress)
    a = clamp(alpha) * ease_out_cubic(p)
    if a <= 0.001:
        return Rect(x, y, 0.0, 0.0)

    slide_y = (1.0 - ease_out_cubic(p)) * 14.0
    grp = group or label
    accent = accent_color if accent_color is not None else theme.sky

    bar_offset = 18.0 if (accent_bar and align == "left") else 0.0
    cur_y = y + slide_y
    total_left = x + bar_offset
    total_right = x + bar_offset
    total_top = cur_y
    total_bottom = cur_y

    if eyebrow:
        eb_rect = draw_text(
            canvas,
            eyebrow.upper(),
            x=x + bar_offset,
            y=cur_y,
            max_width=max(40.0, max_width - bar_offset),
            size=22.0,
            kind="mono",
            weight="medium",
            color=accent,
            align=align,
            line_height=1.2,
            alpha=a * 0.92,
            theme=theme,
            bboxes=bboxes,
            label=f"{label}_eyebrow",
            group=grp,
            essential=False,
            check_overlap=False,
        )
        cur_y = eb_rect.bottom + 8.0
        total_left = min(total_left, eb_rect.x)
        total_right = max(total_right, eb_rect.right)
        total_bottom = max(total_bottom, eb_rect.bottom)

    title_rect = draw_text(
        canvas,
        text,
        x=x + bar_offset,
        y=cur_y,
        max_width=max(40.0, max_width - bar_offset),
        size=size,
        kind="sans",
        weight="semibold",
        color=color if color is not None else theme.text,
        align=align,
        line_height=1.16,
        alpha=a,
        shadow=False,
        theme=theme,
        bboxes=bboxes,
        label=label,
        group=grp,
    )

    total_left = min(total_left, title_rect.x) if eyebrow else title_rect.x
    total_right = max(total_right, title_rect.right)
    total_top = min(total_top, title_rect.y)
    total_bottom = max(total_bottom, title_rect.bottom)

    if subtitle:
        sub_y = title_rect.bottom + 10.0
        sub_rect = draw_text(
            canvas,
            subtitle,
            x=x + bar_offset,
            y=sub_y,
            max_width=max(40.0, max_width - bar_offset),
            size=subtitle_size,
            kind="sans",
            weight="regular",
            color=subtitle_color if subtitle_color is not None else theme.text_muted,
            align=align,
            line_height=1.28,
            alpha=a * 0.96,
            theme=theme,
            bboxes=bboxes,
            label=f"{label}_subtitle",
            group=grp,
        )
        total_left = min(total_left, sub_rect.x)
        total_right = max(total_right, sub_rect.right)
        total_bottom = max(total_bottom, sub_rect.bottom)

    if accent_bar:
        if align == "left":
            bar_h = max(title_rect.h, total_bottom - total_top)
            bar_x = x
            bar_y = total_top + 4.0
            bh = max(12.0, (bar_h - 8.0) * ease_out_cubic(p))
            glow_p = skia.Paint(Color=parse_hex(accent, 0.55 * a), AntiAlias=True)
            glow_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 6.0))
            canvas.drawRoundRect(skia.Rect.MakeXYWH(bar_x, bar_y, 5.0, bh), 2.5, 2.5, glow_p)

            bar_p = skia.Paint(AntiAlias=True)
            bar_p.setShader(
                skia.GradientShader.MakeLinear(
                    points=[(bar_x, bar_y), (bar_x, bar_y + bh)],
                    colors=[parse_hex(accent, a), parse_hex(theme.cyan, a)],
                )
            )
            canvas.drawRoundRect(skia.Rect.MakeXYWH(bar_x, bar_y, 5.0, bh), 2.5, 2.5, bar_p)
            total_left = min(total_left, bar_x)
        else:
            # Sleek horizontal accent underline for centered/right titles
            line_w = min(220.0, max(72.0, title_rect.w * 0.35)) * ease_out_cubic(p)
            if align == "center":
                lx = title_rect.cx - line_w * 0.5
            else:
                lx = title_rect.right - line_w
            ly = total_bottom + 12.0
            bar_p = skia.Paint(AntiAlias=True)
            bar_p.setShader(
                skia.GradientShader.MakeLinear(
                    points=[(lx, ly), (lx + line_w, ly)],
                    colors=[parse_hex(accent, a), parse_hex(theme.cyan, a)],
                )
            )
            canvas.drawRoundRect(skia.Rect.MakeXYWH(lx, ly, line_w, 4.0), 2.0, 2.0, bar_p)
            total_bottom = ly + 4.0

    return Rect(total_left, total_top, max(0.0, total_right - total_left), max(0.0, total_bottom - total_top))


_MATH_TOKEN_RE = re.compile(r"(\^\{[^}]+\}|\^[A-Za-z0-9\+\-\(\)]|_\{[^}]+\}|_[A-Za-z0-9\+\-\(\)]|[^^_]+)")

_SYMBOL_SUBS = {
    "\\pi": "π",
    "\\theta": "θ",
    "\\lambda": "λ",
    "\\sigma": "σ",
    "\\Sigma": "Σ",
    "\\Delta": "Δ",
    "\\delta": "δ",
    "\\alpha": "α",
    "\\beta": "β",
    "\\gamma": "γ",
    "\\omega": "ω",
    "\\mu": "μ",
    "\\phi": "φ",
    "\\epsilon": "ε",
    "\\infty": "∞",
    "\\approx": "≈",
    "\\neq": "≠",
    "\\leq": "≤",
    "\\geq": "≥",
    "\\cdot": "·",
    "\\times": "×",
    "\\pm": "±",
    "\\to": "→",
    "\\rightarrow": "→",
    "\\leftarrow": "←",
    "\\partial": "∂",
    "\\nabla": "∇",
    "\\int": "∫",
    "\\sum": "∑",
    "\\sqrt": "√",
}


def _replace_math_symbols(text: str) -> str:
    out = text
    for k, v in _SYMBOL_SUBS.items():
        if k in out:
            out = out.replace(k, v)
    return out


def _expand_highlights(
    segments: list[tuple[str, str | int | None, str]],
    highlight: dict[str, str | int] | None,
) -> list[tuple[str, str | int | None, str]]:
    if not highlight:
        return segments
    # Sort keys longest-first so longer tokens match before single-char tokens.
    keys = sorted((k for k in highlight if k), key=len, reverse=True)
    if not keys:
        return segments
    pattern = re.compile("(" + "|".join(re.escape(k) for k in keys) + ")")
    out: list[tuple[str, str | int | None, str]] = []
    for txt, col, weight in segments:
        if col is not None:
            out.append((txt, col, weight))
            continue
        parts = pattern.split(txt)
        for p in parts:
            if not p:
                continue
            if p in highlight:
                out.append((p, highlight[p], "semibold"))
            else:
                out.append((p, None, weight))
    return out


def draw_equation(
    canvas: skia.Canvas,
    parts_or_text: str | Sequence[tuple],
    x: float | None = None,
    y: float | None = None,
    rect: Rect | None = None,
    size: float = 48.0,
    color: str | int | None = None,
    highlight: dict[str, str | int] | None = None,
    align: str = "center",
    valign: str = "middle",
    alpha: float = 1.0,
    progress: float = 1.0,
    pill: bool = False,
    pill_color: str | int | None = None,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "equation",
    group: str | None = None,
    essential: bool = True,
) -> Rect:
    """Draw a color-coded mathematical expression with superscripts, subscripts, and optional pill backing."""
    p = clamp(progress)
    a = clamp(alpha) * ease_out_cubic(p)
    if a <= 0.001:
        bx = rect.x if rect is not None else float(x or 0.0)
        by = rect.y if rect is not None else float(y or 0.0)
        return Rect(bx, by, 0.0, 0.0)

    base_col = color if color is not None else theme.text
    raw_segments: list[tuple[str, str | int | None, str]] = []
    if isinstance(parts_or_text, str):
        raw_segments.append((_replace_math_symbols(parts_or_text), None, "regular"))
    else:
        for item in parts_or_text:
            if isinstance(item, str):
                raw_segments.append((_replace_math_symbols(item), None, "regular"))
            elif len(item) == 2:
                raw_segments.append((_replace_math_symbols(str(item[0])), item[1], "semibold"))
            else:
                raw_segments.append((_replace_math_symbols(str(item[0])), item[1], str(item[2])))

    segments = _expand_highlights(raw_segments, highlight)

    # Parse superscripts (^...) and subscripts (_...) into layout runs.
    # Run tuple: (text, font, color_or_none, y_offset)
    runs: list[tuple[str, skia.Font, str | int, float]] = []
    sub_size = max(18.0, size * 0.60)

    for seg_txt, seg_col, seg_weight in segments:
        col_val = seg_col if seg_col is not None else base_col
        for m in _MATH_TOKEN_RE.finditer(seg_txt):
            tok = m.group(0)
            if tok.startswith("^"):
                body = tok[2:-1] if tok.startswith("^{") and tok.endswith("}") else tok[1:]
                f = make_font(sub_size, kind="serif", weight=seg_weight, italic=False)
                runs.append((body, f, col_val, -size * 0.36))
            elif tok.startswith("_"):
                body = tok[2:-1] if tok.startswith("_{") and tok.endswith("}") else tok[1:]
                f = make_font(sub_size, kind="serif", weight=seg_weight, italic=False)
                runs.append((body, f, col_val, size * 0.22))
            else:
                # Italicize single ASCII letter variables cleanly while keeping digits/operators upright
                for chunk in re.finditer(r"[A-Za-z]+|[^A-Za-z]+", tok):
                    s = chunk.group(0)
                    is_var = s.isalpha() and len(s) <= 2 and s not in ("sin", "cos", "tan", "log", "exp", "ln", "if")
                    f = make_font(size, kind="serif", weight=seg_weight, italic=is_var)
                    runs.append((s, f, col_val, 0.0))

    base_font = make_font(size, kind="serif", weight="regular")
    bm = base_font.getMetrics()
    base_ascent = float(-bm.fAscent)
    base_descent = float(bm.fDescent)
    total_w = sum(float(f.measureText(t)) for t, f, _, _ in runs)
    min_top_off = min((y_off - float(-f.getMetrics().fAscent) for _, f, _, y_off in runs), default=-base_ascent)
    max_bot_off = max((y_off + float(f.getMetrics().fDescent) for _, f, _, y_off in runs), default=base_descent)
    total_h = max(base_ascent + base_descent, max_bot_off - min_top_off)

    pad_x = 34.0 if pill else 0.0
    pad_y = 18.0 if pill else 0.0
    box_w = total_w + 2.0 * pad_x
    box_h = total_h + 2.0 * pad_y

    lift_y = (1.0 - ease_out_cubic(p)) * 14.0
    if rect is not None:
        if align == "left":
            bx = rect.x
        elif align == "right":
            bx = rect.right - box_w
        else:
            bx = rect.cx - box_w * 0.5
        if valign == "top":
            by = rect.y
        elif valign == "bottom":
            by = rect.bottom - box_h
        else:
            by = rect.cy - box_h * 0.5
    else:
        ax = float(x or 0.0)
        ay = float(y or 0.0)
        if align == "left":
            bx = ax
        elif align == "right":
            bx = ax - box_w
        else:
            bx = ax - box_w * 0.5
        if valign == "top":
            by = ay
        elif valign == "bottom":
            by = ay - box_h
        else:
            by = ay - box_h * 0.5
    by += lift_y

    out_rect = Rect(bx, by, box_w, box_h)

    if pill:
        accent = pill_color if pill_color is not None else theme.blue
        bg_paint = skia.Paint(Color=parse_hex(theme.surface, 0.90 * a), AntiAlias=True)
        bg_paint.setImageFilter(
            skia.ImageFilters.DropShadow(0.0, 8.0, 14.0, 14.0, parse_hex("#000000", 0.45 * a))
        )
        rr = min(20.0, box_h * 0.35)
        canvas.drawRoundRect(out_rect.to_skia(), rr, rr, bg_paint)

        border_paint = skia.Paint(
            Color=parse_hex(accent, 0.55 * a),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=1.8,
            AntiAlias=True,
        )
        canvas.drawRoundRect(out_rect.to_skia(), rr, rr, border_paint)

    cursor_x = bx + pad_x
    baseline_y = by + pad_y - min_top_off
    for txt, f, col_val, y_off in runs:
        col_int = parse_hex(col_val, a)
        # Subtle glow on highlighted tokens
        if col_val != base_col:
            glow_p = skia.Paint(Color=parse_hex(col_val, 0.32 * a), AntiAlias=True)
            glow_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 4.0))
            canvas.drawString(txt, cursor_x, baseline_y + y_off, f, glow_p)
        p_txt = skia.Paint(Color=col_int, AntiAlias=True)
        canvas.drawString(txt, cursor_x, baseline_y + y_off, f, p_txt)
        cursor_x += float(f.measureText(txt))

    if bboxes is not None and out_rect.w > 0.0 and out_rect.h > 0.0:
        bboxes.add(
            BBoxRecord(
                label=label,
                rect=out_rect,
                kind="equation",
                font_size=float(size),
                group=group,
                check_overlap=True,
                essential=essential,
            )
        )
    return out_rect

"""Backgrounds, cards, badges, callouts, syntax-highlighted code blocks, focus rings, and counters."""

from __future__ import annotations

import math
import re
from typing import Iterable

import skia

from explainervids.core.easing import clamp, ease_out_cubic, pulse
from explainervids.core.layout import BBoxCollector, BBoxRecord, Rect
from explainervids.primitives.text import draw_text
from explainervids.theme import (
    DEFAULT_THEME,
    HEIGHT,
    WIDTH,
    Theme,
    lerp_color,
    make_font,
    parse_hex,
)


def draw_bg(
    canvas: skia.Canvas,
    theme: Theme = DEFAULT_THEME,
    style: str = "radial",
    accent: str | int | None = None,
    grid: bool = False,
    grid_spacing: float = 64.0,
    grid_alpha: float = 0.055,
    vignette: bool = True,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> None:
    """Fill canvas with a rich dark scientific background, optional grid, accent glow, and vignette."""
    w, h = float(width), float(height)
    full = skia.Rect.MakeXYWH(0.0, 0.0, w, h)

    bg_paint = skia.Paint(AntiAlias=True)
    if style == "solid":
        bg_paint.setColor(parse_hex(theme.bg, 1.0))
    elif style == "linear":
        bg_paint.setShader(
            skia.GradientShader.MakeLinear(
                points=[(0.0, 0.0), (w, h)],
                colors=[parse_hex(theme.bg_center, 1.0), parse_hex(theme.bg, 1.0)],
            )
        )
    else:
        bg_paint.setShader(
            skia.GradientShader.MakeRadial(
                center=(w * 0.5, h * 0.42),
                radius=max(w, h) * 0.72,
                colors=[parse_hex(theme.bg_center, 1.0), parse_hex(theme.bg, 1.0)],
            )
        )
    canvas.drawRect(full, bg_paint)

    if accent is not None:
        orb = skia.Paint(AntiAlias=True)
        orb.setShader(
            skia.GradientShader.MakeRadial(
                center=(w * 0.5, h * 0.46),
                radius=max(w, h) * 0.48,
                colors=[parse_hex(accent, 0.14), parse_hex(accent, 0.0)],
            )
        )
        canvas.drawRect(full, orb)

    if grid and grid_spacing > 8.0:
        gp = skia.Paint(
            Color=parse_hex(theme.text_muted, clamp(grid_alpha)),
            StrokeWidth=1.0,
            AntiAlias=False,
        )
        x = grid_spacing
        while x < w:
            canvas.drawLine(x, 0.0, x, h, gp)
            x += grid_spacing
        y = grid_spacing
        while y < h:
            canvas.drawLine(0.0, y, w, y, gp)
            y += grid_spacing

    if vignette and theme.is_dark:
        vig = skia.Paint(AntiAlias=True)
        vig.setShader(
            skia.GradientShader.MakeRadial(
                center=(w * 0.5, h * 0.5),
                radius=max(w, h) * 0.68,
                colors=[parse_hex("#000000", 0.0), parse_hex("#000000", 0.34)],
                positions=[0.55, 1.0],
            )
        )
        canvas.drawRect(full, vig)


def draw_card(
    canvas: skia.Canvas,
    rect: Rect,
    title: str | None = None,
    body: str | None = None,
    accent: str | int | None = None,
    fill: str | int | None = None,
    border: str | int | None = None,
    radius: float | None = None,
    alpha: float = 1.0,
    progress: float = 1.0,
    elevation: float = 1.0,
    accent_bar: str | None = "top",
    title_size: float = 34.0,
    body_size: float = 30.0,
    padding: float = 24.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str | None = None,
    group: str | None = None,
    essential: bool = True,
    check_overlap: bool = True,
) -> Rect:
    """Draw a polished dark elevated card with subtle gradient fill, crisp border, and optional content."""
    p = clamp(progress)
    e = ease_out_cubic(p)
    a = clamp(alpha) * e
    if a <= 0.001:
        return rect

    lift_y = (1.0 - e) * 16.0
    r_draw = rect.translate(0.0, lift_y)
    rad = float(theme.radius if radius is None else radius)
    grp = group or label or f"card_{int(rect.x)}_{int(rect.y)}"

    sk_rect = r_draw.to_skia()
    rrect = skia.RRect.MakeRectXY(sk_rect, rad, rad)

    # Card surface gradient + soft elevation drop shadow
    bg_paint = skia.Paint(AntiAlias=True)
    if fill is not None:
        bg_paint.setColor(parse_hex(fill, a))
    else:
        top_c = lerp_color(theme.surface, theme.surface_hi, 0.42)
        bot_c = parse_hex(theme.surface, 1.0)
        bg_paint.setShader(
            skia.GradientShader.MakeLinear(
                points=[(r_draw.x, r_draw.y), (r_draw.x, r_draw.bottom)],
                colors=[parse_hex(top_c, 0.96 * a), parse_hex(bot_c, 0.96 * a)],
            )
        )
    if elevation > 0.0:
        blur = 14.0 * elevation
        bg_paint.setImageFilter(
            skia.ImageFilters.DropShadow(0.0, 8.0 * elevation, blur, blur, parse_hex("#000000", 0.42 * a))
        )
    canvas.drawRRect(rrect, bg_paint)

    # Optional clipped accent bar
    if accent is not None and accent_bar in ("top", "left"):
        canvas.save()
        canvas.clipRRect(rrect, doAntiAlias=True)
        bar_p = skia.Paint(Color=parse_hex(accent, 0.92 * a), AntiAlias=True)
        if accent_bar == "top":
            canvas.drawRect(skia.Rect.MakeXYWH(r_draw.x, r_draw.y, r_draw.w, 4.5), bar_p)
            glow_p = skia.Paint(AntiAlias=True)
            glow_p.setShader(
                skia.GradientShader.MakeLinear(
                    points=[(r_draw.x, r_draw.y), (r_draw.x, r_draw.y + 42.0)],
                    colors=[parse_hex(accent, 0.14 * a), parse_hex(accent, 0.0)],
                )
            )
            canvas.drawRect(skia.Rect.MakeXYWH(r_draw.x, r_draw.y, r_draw.w, 42.0), glow_p)
        else:
            canvas.drawRect(skia.Rect.MakeXYWH(r_draw.x, r_draw.y, 5.0, r_draw.h), bar_p)
        canvas.restore()

    # Crisp quiet hairline border (accent belongs to the bar/title, not a loud full outline)
    b_col = border if border is not None else theme.border
    b_alpha = 0.95 * a
    border_paint = skia.Paint(
        Color=parse_hex(b_col, b_alpha),
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=1.25,
        AntiAlias=True,
    )
    canvas.drawRRect(rrect, border_paint)

    # Optional inner title & body
    inner = r_draw.pad(
        padding + (4.0 if accent is not None and accent_bar == "top" else 0.0),
        padding,
        padding,
        padding + (6.0 if accent is not None and accent_bar == "left" else 0.0),
    )
    cur_y = inner.y
    if title:
        t_rect = draw_text(
            canvas,
            title,
            x=inner.x,
            y=cur_y,
            max_width=inner.w,
            size=title_size,
            weight="bold",
            color=accent if accent is not None else theme.text,
            alpha=a,
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_title",
            group=grp,
            essential=essential,
            check_overlap=False,
        )
        cur_y = t_rect.bottom + 12.0
    if body:
        draw_text(
            canvas,
            body,
            x=inner.x,
            y=cur_y,
            max_width=inner.w,
            size=body_size,
            weight="regular",
            color=theme.text_muted if title else theme.text,
            line_height=1.32,
            alpha=a,
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_body",
            group=grp,
            essential=essential,
            check_overlap=False,
        )

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=label or grp,
                rect=r_draw,
                kind="card",
                font_size=None,
                group=grp,
                check_overlap=check_overlap,
                essential=essential,
            )
        )
    return r_draw


def draw_badge(
    canvas: skia.Canvas,
    text: str,
    x: float,
    y: float,
    color: str | int | None = None,
    text_color: str | int | None = None,
    status: str | None = None,
    dot: bool = False,
    size: float = 30.0,
    align: str = "left",
    alpha: float = 1.0,
    pill: bool = True,
    filled: bool = False,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str | None = None,
    group: str | None = None,
    essential: bool = True,
    check_overlap: bool = True,
) -> Rect:
    """Draw a sleek borderless two-tone status badge or accent pill."""
    a = clamp(alpha)
    if a <= 0.001 or not text:
        return Rect(x, y, 0.0, 0.0)

    col = color if color is not None else theme.sky
    font = make_font(size, kind="sans", weight="medium")
    metrics = font.getMetrics()
    ascent = float(-metrics.fAscent)
    descent = float(metrics.fDescent)
    tw = float(font.measureText(text))
    th = ascent + descent

    pad_x = max(16.0, size * 0.56)
    pad_y = max(7.0, size * 0.24)
    dot_space = (size * 0.48 + 8.0) if dot else 0.0
    bw = tw + dot_space + 2.0 * pad_x
    bh = th + 2.0 * pad_y

    if align == "center":
        bx = x - bw * 0.5
    elif align == "right":
        bx = x - bw
    else:
        bx = x
    by = y

    out_rect = Rect(bx, by, bw, bh)
    rad = bh * 0.5 if pill else 8.0

    if status is not None:
        bg_hex, fg_hex = theme.status_pair(status)
        fill_p = skia.Paint(Color=parse_hex(bg_hex, 0.96 * a), AntiAlias=True)
        canvas.drawRoundRect(out_rect.to_skia(), rad, rad, fill_p)
        fg = text_color if text_color is not None else fg_hex
        dot_col = {
            "safe": theme.green,
            "success": theme.green,
            "pass": theme.green,
            "caution": theme.amber,
            "warn": theme.amber,
            "danger": theme.red,
            "error": theme.red,
            "fail": theme.red,
        }.get(status, theme.sky)
    else:
        fill_p = skia.Paint(Color=parse_hex(col, (0.92 if filled else 0.16) * a), AntiAlias=True)
        canvas.drawRoundRect(out_rect.to_skia(), rad, rad, fill_p)
        if not filled:
            border_p = skia.Paint(
                Color=parse_hex(col, 0.42 * a),
                Style=skia.Paint.kStroke_Style,
                StrokeWidth=1.2,
                AntiAlias=True,
            )
            canvas.drawRoundRect(out_rect.to_skia(), rad, rad, border_p)
        fg = text_color if text_color is not None else (theme.bg if filled else col)
        dot_col = col

    if dot:
        dr = max(4.0, size * 0.14)
        canvas.drawCircle(bx + pad_x + dr, by + bh * 0.5, dr, skia.Paint(Color=parse_hex(dot_col, a), AntiAlias=True))

    txt_p = skia.Paint(Color=parse_hex(fg, a), AntiAlias=True)
    baseline = by + pad_y + ascent
    canvas.drawString(text, bx + pad_x + dot_space, baseline, font, txt_p)

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=label or f"badge:{text[:20]}",
                rect=out_rect,
                kind="badge",
                font_size=float(size),
                group=group,
                check_overlap=check_overlap,
                essential=essential,
            )
        )
    return out_rect


def draw_callout(
    canvas: skia.Canvas,
    rect: Rect,
    text: str,
    title: str | None = None,
    accent: str | int | None = None,
    icon: str | None = None,
    size: float = 32.0,
    title_size: float = 34.0,
    alpha: float = 1.0,
    progress: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "callout",
    group: str | None = None,
    essential: bool = True,
) -> Rect:
    """Draw a highlighted takeaway callout box with a glowing left accent bar."""
    p = clamp(progress)
    e = ease_out_cubic(p)
    a = clamp(alpha) * e
    if a <= 0.001:
        return rect

    acc = accent if accent is not None else theme.amber
    grp = group or label
    r_draw = rect.translate((1.0 - e) * 14.0, 0.0)
    rad = min(14.0, theme.radius)
    rrect = skia.RRect.MakeRectXY(r_draw.to_skia(), rad, rad)

    # Tinted fill
    bg_p = skia.Paint(Color=parse_hex(lerp_color(theme.surface, acc, 0.11), 0.94 * a), AntiAlias=True)
    canvas.drawRRect(rrect, bg_p)

    # Clipped left glowing stripe
    canvas.save()
    canvas.clipRRect(rrect, doAntiAlias=True)
    stripe_glow = skia.Paint(Color=parse_hex(acc, 0.55 * a), AntiAlias=True)
    stripe_glow.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 8.0))
    canvas.drawRect(skia.Rect.MakeXYWH(r_draw.x, r_draw.y, 10.0, r_draw.h), stripe_glow)
    stripe_p = skia.Paint(Color=parse_hex(acc, 0.96 * a), AntiAlias=True)
    canvas.drawRect(skia.Rect.MakeXYWH(r_draw.x, r_draw.y, 6.0, r_draw.h), stripe_p)
    canvas.restore()

    border_p = skia.Paint(
        Color=parse_hex(acc, 0.42 * a),
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=1.5,
        AntiAlias=True,
    )
    canvas.drawRRect(rrect, border_p)

    inner = r_draw.pad(20.0, 24.0, 20.0, 28.0)
    cur_y = inner.y
    if title:
        heading = f"{icon}  {title}" if icon else title
        t_rect = draw_text(
            canvas,
            heading,
            x=inner.x,
            y=cur_y,
            max_width=inner.w,
            size=title_size,
            weight="bold",
            color=acc,
            alpha=a,
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_title",
            group=grp,
            essential=essential,
            check_overlap=False,
        )
        cur_y = t_rect.bottom + 8.0
        body_text = text
    else:
        body_text = f"{icon}  {text}" if icon else text

    draw_text(
        canvas,
        body_text,
        x=inner.x,
        y=cur_y,
        max_width=inner.w,
        size=size,
        weight="regular",
        color=theme.text,
        line_height=1.32,
        alpha=a,
        theme=theme,
        bboxes=bboxes,
        label=f"{grp}_body",
        group=grp,
        essential=essential,
        check_overlap=False,
    )

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=label,
                rect=r_draw,
                kind="callout",
                font_size=None,
                group=grp,
                check_overlap=True,
                essential=essential,
            )
        )
    return r_draw


_CODE_TOKEN_RE = re.compile(
    r"(#[^\n]*|//[^\n]*|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"
    r"|\b(?:def|class|return|if|elif|else|for|while|in|import|from|as|with|try|except|raise|pass|yield|async|await|True|False|None|const|let|var|function|uniform|half4|float2|float3|float4|float|int|return)\b"
    r"|\b[0-9]+(?:\.[0-9]+)?\b"
    r"|\b[A-Za-z_][A-Za-z0-9_]*(?=\s*\())"
)


def _tokenize_code_line(line: str, theme: Theme) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    for m in _CODE_TOKEN_RE.finditer(line):
        if m.start() > pos:
            tokens.append((line[pos : m.start()], theme.text))
        tok = m.group(0)
        if tok.startswith("#") or tok.startswith("//"):
            col = theme.text_dim
        elif tok.startswith('"') or tok.startswith("'"):
            col = theme.green
        elif tok[0].isdigit():
            col = theme.amber
        elif m.end() < len(line) and line[m.end() :].lstrip().startswith("(") and tok not in (
            "if",
            "elif",
            "for",
            "while",
            "return",
            "def",
            "class",
        ):
            col = theme.blue
        else:
            col = theme.purple
        tokens.append((tok, col))
        pos = m.end()
    if pos < len(line):
        tokens.append((line[pos:], theme.text))
    return tokens


def draw_code_block(
    canvas: skia.Canvas,
    rect: Rect,
    code: str,
    title: str | None = None,
    highlight_lines: Iterable[int] | None = None,
    size: float = 30.0,
    line_numbers: bool = True,
    alpha: float = 1.0,
    progress: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "code_block",
    group: str | None = None,
    essential: bool = True,
) -> Rect:
    """Draw a syntax-highlighted dark code window with optional title bar and highlighted lines."""
    p = clamp(progress)
    e = ease_out_cubic(p)
    a = clamp(alpha) * e
    if a <= 0.001:
        return rect

    grp = group or label
    rad = float(theme.radius)
    rrect = skia.RRect.MakeRectXY(rect.to_skia(), rad, rad)

    bg_p = skia.Paint(Color=parse_hex(theme.surface_code, 0.97 * a), AntiAlias=True)
    bg_p.setImageFilter(
        skia.ImageFilters.DropShadow(0.0, 10.0, 16.0, 16.0, parse_hex("#000000", 0.45 * a))
    )
    canvas.drawRRect(rrect, bg_p)

    header_h = 44.0 if title is not None else 0.0
    canvas.save()
    canvas.clipRRect(rrect, doAntiAlias=True)

    if header_h > 0.0:
        hdr_p = skia.Paint(Color=parse_hex(theme.surface, 0.95 * a), AntiAlias=True)
        canvas.drawRect(skia.Rect.MakeXYWH(rect.x, rect.y, rect.w, header_h), hdr_p)
        sep_p = skia.Paint(Color=parse_hex(theme.border, 0.7 * a), StrokeWidth=1.0)
        canvas.drawLine(rect.x, rect.y + header_h, rect.right, rect.y + header_h, sep_p)

        # Window dots
        for i, dc in enumerate((theme.red, theme.amber, theme.green)):
            dp = skia.Paint(Color=parse_hex(dc, 0.72 * a), AntiAlias=True)
            canvas.drawCircle(rect.x + 22.0 + i * 20.0, rect.y + header_h * 0.5, 5.5, dp)

        if title:
            hf = make_font(max(24.0, min(28.0, size * 0.85)), kind="mono", weight="semibold")
            hm = hf.getMetrics()
            ht = skia.Paint(Color=parse_hex(theme.text_muted, a), AntiAlias=True)
            hy = rect.y + header_h * 0.5 - (hm.fAscent + hm.fDescent) * 0.5
            canvas.drawString(title, rect.x + 88.0, hy, hf, ht)

    lines = code.strip("\n").splitlines()
    hl_set = set(int(i) for i in (highlight_lines or ()))
    font = make_font(size, kind="mono", weight="regular")
    fm = font.getMetrics()
    ascent = float(-fm.fAscent)
    step = float(size) * 1.42

    pad_x = 22.0
    pad_y = 18.0
    gutter_w = (float(font.measureText(str(max(1, len(lines))))) + 22.0) if line_numbers else 0.0
    code_top = rect.y + header_h + pad_y

    visible_count = max(1, int(math.ceil(len(lines) * p))) if lines else 0
    for idx, ln in enumerate(lines[:visible_count], start=1):
        row_y = code_top + (idx - 1) * step
        if row_y + step > rect.bottom - 8.0:
            break
        is_hl = idx in hl_set
        line_alpha = a if (not hl_set or is_hl) else a * 0.55
        if is_hl:
            hl_bg = skia.Paint(Color=parse_hex(theme.blue, 0.16 * a), AntiAlias=True)
            canvas.drawRect(skia.Rect.MakeXYWH(rect.x, row_y - 4.0, rect.w, step), hl_bg)
            hl_bar = skia.Paint(Color=parse_hex(theme.blue, 0.95 * a), AntiAlias=True)
            canvas.drawRect(skia.Rect.MakeXYWH(rect.x, row_y - 4.0, 4.5, step), hl_bar)

        baseline = row_y + ascent
        if line_numbers:
            num_str = str(idx)
            nw = float(font.measureText(num_str))
            npaint = skia.Paint(Color=parse_hex(theme.text_dim, 0.78 * line_alpha), AntiAlias=True)
            canvas.drawString(num_str, rect.x + pad_x + gutter_w - 18.0 - nw, baseline, font, npaint)

        cx = rect.x + pad_x + gutter_w
        for tok, tcol in _tokenize_code_line(ln, theme):
            tp = skia.Paint(Color=parse_hex(tcol, line_alpha), AntiAlias=True)
            canvas.drawString(tok, cx, baseline, font, tp)
            cx += float(font.measureText(tok))

    canvas.restore()

    border_p = skia.Paint(
        Color=parse_hex(theme.border_hi, 0.72 * a),
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=1.5,
        AntiAlias=True,
    )
    canvas.drawRRect(rrect, border_p)

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=label,
                rect=rect,
                kind="code",
                font_size=float(size),
                group=grp,
                check_overlap=True,
                essential=essential,
            )
        )
    return rect


def draw_focus_ring(
    canvas: skia.Canvas,
    rect: Rect,
    color: str | int | None = None,
    t: float = 0.0,
    padding: float = 8.0,
    radius: float | None = None,
    stroke_w: float = 3.0,
    glow: float = 12.0,
    alpha: float = 1.0,
    pulse_speed: float = 2.5,
    theme: Theme = DEFAULT_THEME,
) -> None:
    """Draw an animated glowing focus halo around `rect` (decorative, non-blocking)."""
    a = clamp(alpha)
    if a <= 0.001:
        return
    col = color if color is not None else theme.cyan
    breathe = pulse(t, period=max(0.2, pulse_speed))
    pad = padding + 2.5 * breathe
    ring_rect = Rect(rect.x - pad, rect.y - pad, rect.w + 2.0 * pad, rect.h + 2.0 * pad)
    rad = float(theme.radius + 4.0 if radius is None else radius)

    # Outer soft glow
    glow_p = skia.Paint(
        Color=parse_hex(col, (0.35 + 0.30 * breathe) * a),
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=stroke_w + 4.0,
        AntiAlias=True,
    )
    glow_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, glow))
    canvas.drawRoundRect(ring_rect.to_skia(), rad, rad, glow_p)

    # Crisp inner ring
    stroke_p = skia.Paint(
        Color=parse_hex(col, (0.78 + 0.22 * breathe) * a),
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=stroke_w,
        AntiAlias=True,
    )
    canvas.drawRoundRect(ring_rect.to_skia(), rad, rad, stroke_p)


def draw_counter(
    canvas: skia.Canvas,
    value: float,
    x: float | None = None,
    y: float | None = None,
    rect: Rect | None = None,
    fmt: str = "{:,.0f}",
    prefix: str = "",
    suffix: str = "",
    caption: str | None = None,
    size: float = 72.0,
    caption_size: float = 30.0,
    color: str | int | None = None,
    align: str = "center",
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "counter",
    group: str | None = None,
    essential: bool = True,
) -> Rect:
    """Draw a large animated KPI counter with optional prefix, suffix, and caption."""
    a = clamp(alpha)
    if a <= 0.001:
        bx = rect.x if rect is not None else float(x or 0.0)
        by = rect.y if rect is not None else float(y or 0.0)
        return Rect(bx, by, 0.0, 0.0)

    col = color if color is not None else theme.cyan
    grp = group or label
    num_str = f"{prefix}{fmt.format(value)}{suffix}"

    font = make_font(size, kind="sans", weight="bold")
    fm = font.getMetrics()
    ascent = float(-fm.fAscent)
    descent = float(fm.fDescent)
    nw = float(font.measureText(num_str))
    nh = ascent + descent

    cap_h = 0.0
    cap_font = make_font(caption_size, kind="sans", weight="regular")
    cap_w = 0.0
    if caption:
        cm = cap_font.getMetrics()
        cap_h = float(cm.fDescent - cm.fAscent) + 10.0
        cap_w = float(cap_font.measureText(caption))

    total_w = max(nw, cap_w)
    total_h = nh + cap_h

    if rect is not None:
        if align == "left":
            bx = rect.x
        elif align == "right":
            bx = rect.right - total_w
        else:
            bx = rect.cx - total_w * 0.5
        by = rect.cy - total_h * 0.5
    else:
        ax = float(x or 0.0)
        ay = float(y or 0.0)
        if align == "left":
            bx = ax
        elif align == "right":
            bx = ax - total_w
        else:
            bx = ax - total_w * 0.5
        by = ay

    if align == "left":
        nx = bx
    elif align == "right":
        nx = bx + total_w - nw
    else:
        nx = bx + (total_w - nw) * 0.5

    # Soft glow behind number
    glow_p = skia.Paint(Color=parse_hex(col, 0.30 * a), AntiAlias=True)
    glow_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 8.0))
    canvas.drawString(num_str, nx, by + ascent, font, glow_p)

    num_p = skia.Paint(Color=parse_hex(col, a), AntiAlias=True)
    canvas.drawString(num_str, nx, by + ascent, font, num_p)

    if caption:
        if align == "left":
            cx = bx
        elif align == "right":
            cx = bx + total_w - cap_w
        else:
            cx = bx + (total_w - cap_w) * 0.5
        cm = cap_font.getMetrics()
        cap_p = skia.Paint(Color=parse_hex(theme.text_muted, a), AntiAlias=True)
        canvas.drawString(caption, cx, by + nh + 10.0 - float(cm.fAscent), cap_font, cap_p)

    out_rect = Rect(bx, by, total_w, total_h)
    if bboxes is not None and out_rect.w > 0.0 and out_rect.h > 0.0:
        bboxes.add(
            BBoxRecord(
                label=label,
                rect=out_rect,
                kind="counter",
                font_size=float(caption_size if caption else size),
                group=grp,
                check_overlap=True,
                essential=essential,
            )
        )
    return out_rect

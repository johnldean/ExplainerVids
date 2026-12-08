"""Publication-grade animated 2D axes, bar charts, line plots, and stacked bar charts."""

from __future__ import annotations

import math
from typing import Callable, Sequence

import skia

from explainervids.core.easing import clamp, ease_out_cubic, stagger
from explainervids.core.layout import BBoxCollector, BBoxRecord, Rect
from explainervids.primitives.text import draw_text
from explainervids.theme import DEFAULT_THEME, Theme, lerp_color, make_font, parse_hex


def _make_rrect_radii(sk_rect: skia.Rect, radii: list[tuple[float, float]]) -> skia.RRect:
    rr = skia.RRect()
    rr.setRectRadii(sk_rect, [skia.Point(float(rx), float(ry)) for rx, ry in radii])
    return rr


def _nice_range(lo: float, hi: float, pad_top: float = 0.08) -> tuple[float, float]:
    if abs(hi - lo) < 1e-9:
        return (lo - 1.0, hi + 1.0)
    span = hi - lo
    return (lo, hi + span * pad_top)


def draw_axes_2d(
    canvas: skia.Canvas,
    rect: Rect,
    x_range: tuple[float, float] = (0.0, 1.0),
    y_range: tuple[float, float] = (0.0, 1.0),
    x_label: str | None = None,
    y_label: str | None = None,
    title: str | None = None,
    x_ticks: int = 5,
    y_ticks: int = 5,
    x_fmt: str | Callable[[float], str] = "{:.1f}",
    y_fmt: str | Callable[[float], str] = "{:.1f}",
    grid: bool = True,
    alpha: float = 1.0,
    progress: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    group: str | None = None,
) -> dict:
    """Draw clean dark 2D coordinate axes and return a coordinate mapper dict."""
    p = clamp(progress)
    e = ease_out_cubic(p)
    a = clamp(alpha) * e
    grp = group or f"axes_{int(rect.x)}_{int(rect.y)}"

    top_pad = 54.0 if title else 16.0
    bottom_pad = 84.0 if x_label else 48.0
    left_pad = 112.0 if y_label else 76.0
    right_pad = 24.0

    plot = Rect(
        rect.x + left_pad,
        rect.y + top_pad,
        max(60.0, rect.w - left_pad - right_pad),
        max(60.0, rect.h - top_pad - bottom_pad),
    )

    x0, x1 = float(x_range[0]), float(x_range[1])
    y0, y1 = float(y_range[0]), float(y_range[1])
    if abs(x1 - x0) < 1e-9:
        x1 = x0 + 1.0
    if abs(y1 - y0) < 1e-9:
        y1 = y0 + 1.0

    def to_px(xv: float, yv: float) -> tuple[float, float]:
        ux = (float(xv) - x0) / (x1 - x0)
        uy = (float(yv) - y0) / (y1 - y0)
        return (plot.x + ux * plot.w, plot.bottom - uy * plot.h)

    if a <= 0.001:
        return {"plot_rect": plot, "to_px": to_px, "x_range": (x0, x1), "y_range": (y0, y1)}

    # Subtle chart panel backing
    panel_p = skia.Paint(Color=parse_hex(theme.surface, 0.55 * a), AntiAlias=True)
    canvas.drawRoundRect(plot.to_skia(), 10.0, 10.0, panel_p)

    # Title
    if title:
        draw_text(
            canvas,
            title,
            x=plot.x,
            y=rect.y,
            max_width=plot.w,
            size=34.0,
            weight="bold",
            color=theme.text,
            alpha=a,
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_title",
            group=grp,
            check_overlap=False,
        )

    tick_font = make_font(24.0, kind="sans", weight="regular")
    tm = tick_font.getMetrics()
    grid_p = skia.Paint(Color=parse_hex(theme.border, 0.45 * a), StrokeWidth=1.0, AntiAlias=True)
    tick_txt_p = skia.Paint(Color=parse_hex(theme.text_muted, 0.90 * a), AntiAlias=True)

    # Y ticks & horizontal gridlines
    if y_ticks >= 2:
        for i in range(y_ticks):
            u = i / (y_ticks - 1)
            yv = y0 + u * (y1 - y0)
            py = plot.bottom - u * plot.h
            if grid and i > 0:
                canvas.drawLine(plot.x, py, plot.right, py, grid_p)
            txt = y_fmt(yv) if callable(y_fmt) else y_fmt.format(yv)
            tw = float(tick_font.measureText(txt))
            canvas.drawString(txt, plot.x - 12.0 - tw, py - (tm.fAscent + tm.fDescent) * 0.5, tick_font, tick_txt_p)

    # X ticks & vertical gridlines
    if x_ticks >= 2:
        for i in range(x_ticks):
            u = i / (x_ticks - 1)
            xv = x0 + u * (x1 - x0)
            px = plot.x + u * plot.w
            if grid and i > 0:
                canvas.drawLine(px, plot.y, px, plot.bottom, grid_p)
            txt = x_fmt(xv) if callable(x_fmt) else x_fmt.format(xv)
            tw = float(tick_font.measureText(txt))
            canvas.drawString(txt, px - tw * 0.5, plot.bottom + 8.0 - float(tm.fAscent), tick_font, tick_txt_p)

    # Crisp X and Y axis lines
    axis_p = skia.Paint(
        Color=parse_hex(theme.border_hi, 0.95 * a),
        StrokeWidth=2.0,
        StrokeCap=skia.Paint.kRound_Cap,
        AntiAlias=True,
    )
    canvas.drawLine(plot.x, plot.bottom, plot.x + plot.w * e, plot.bottom, axis_p)
    canvas.drawLine(plot.x, plot.bottom, plot.x, plot.bottom - plot.h * e, axis_p)

    # Axis labels (>= 30px essential readability)
    if x_label:
        draw_text(
            canvas,
            x_label,
            x=plot.x,
            y=plot.bottom + 44.0,
            max_width=plot.w,
            size=30.0,
            weight="semibold",
            color=theme.text_muted,
            align="center",
            alpha=a,
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_xlabel",
            group=grp,
            check_overlap=False,
        )

    if y_label:
        yf = make_font(30.0, kind="sans", weight="semibold")
        ym = yf.getMetrics()
        yw = float(yf.measureText(y_label))
        yp = skia.Paint(Color=parse_hex(theme.text_muted, a), AntiAlias=True)
        canvas.save()
        canvas.translate(rect.x + 26.0, plot.cy)
        canvas.rotate(-90.0)
        canvas.drawString(y_label, -yw * 0.5, -(ym.fAscent + ym.fDescent) * 0.5, yf, yp)
        canvas.restore()

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=grp,
                rect=rect,
                kind="plot",
                font_size=None,
                group=grp,
                check_overlap=True,
                essential=True,
            )
        )

    return {"plot_rect": plot, "to_px": to_px, "x_range": (x0, x1), "y_range": (y0, y1)}


def draw_bar_chart(
    canvas: skia.Canvas,
    rect: Rect,
    labels: Sequence[str],
    values: Sequence[float],
    colors: Sequence[str | int] | None = None,
    title: str | None = None,
    y_max: float | None = None,
    y_fmt: str | Callable[[float], str] = "{:.0f}",
    show_values: bool = True,
    horizontal: bool = False,
    highlight_index: int | None = None,
    alpha: float = 1.0,
    progress: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    group: str | None = None,
) -> list[Rect]:
    """Draw an animated vertical or horizontal bar chart with gradient fills and crisp labels."""
    p = clamp(progress)
    a = clamp(alpha)
    n = min(len(labels), len(values))
    if a <= 0.001 or n == 0:
        return []

    grp = group or f"bar_chart_{int(rect.x)}_{int(rect.y)}"
    palette = theme.palette()
    bar_colors = [colors[i] if (colors and i < len(colors)) else palette[i % len(palette)] for i in range(n)]
    vals = [max(0.0, float(v)) for v in values[:n]]
    vmax = float(y_max) if y_max is not None else max(1e-6, max(vals) * 1.18)

    top_pad = 58.0 if title else 16.0
    if title:
        draw_text(
            canvas,
            title,
            x=rect.x,
            y=rect.y,
            max_width=rect.w,
            size=34.0,
            weight="bold",
            color=theme.text,
            alpha=a * ease_out_cubic(p),
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_title",
            group=grp,
            check_overlap=False,
        )

    bar_rects: list[Rect] = []
    val_font = make_font(30.0, kind="sans", weight="bold")
    vm = val_font.getMetrics()
    lbl_font = make_font(30.0, kind="sans", weight="regular")
    lm = lbl_font.getMetrics()

    if horizontal:
        max_lbl_w = max((float(lbl_font.measureText(str(lb))) for lb in labels[:n]), default=80.0)
        left_w = min(rect.w * 0.36, max_lbl_w + 24.0)
        val_reserve = 96.0 if show_values else 16.0
        plot = Rect(rect.x + left_w, rect.y + top_pad, max(60.0, rect.w - left_w - val_reserve), max(60.0, rect.h - top_pad - 12.0))
        row_gap = min(22.0, plot.h * 0.22 / max(1, n))
        bar_h = max(14.0, (plot.h - row_gap * (n - 1)) / n)

        # Baseline axis
        ax_p = skia.Paint(Color=parse_hex(theme.border_hi, 0.85 * a), StrokeWidth=2.0, AntiAlias=True)
        canvas.drawLine(plot.x, plot.y - 6.0, plot.x, plot.bottom + 6.0, ax_p)

        for i in range(n):
            bp = stagger(p, 0.0, i, step=0.06, dur=0.65)
            is_hi = highlight_index is None or highlight_index == i
            ba = a * (1.0 if is_hi else 0.38)
            col = bar_colors[i]

            y = plot.y + i * (bar_h + row_gap)
            bw = max(2.0, (vals[i] / vmax) * plot.w * bp)
            br = Rect(plot.x, y, bw, bar_h)
            bar_rects.append(br)

            rad = min(10.0, bar_h * 0.35)
            rrect = _make_rrect_radii(br.to_skia(), [(0, 0), (rad, rad), (rad, rad), (0, 0)])

            if highlight_index == i:
                gp = skia.Paint(Color=parse_hex(col, 0.38 * a), AntiAlias=True)
                gp.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 10.0))
                canvas.drawRRect(rrect, gp)

            fp = skia.Paint(AntiAlias=True)
            fp.setShader(
                skia.GradientShader.MakeLinear(
                    points=[(br.x, br.y), (br.right, br.y)],
                    colors=[parse_hex(lerp_color(col, theme.surface, 0.25), ba), parse_hex(col, ba)],
                )
            )
            canvas.drawRRect(rrect, fp)

            # Category label
            lbl_s = str(labels[i])
            lw = float(lbl_font.measureText(lbl_s))
            lp = skia.Paint(Color=parse_hex(theme.text if is_hi else theme.text_muted, ba), AntiAlias=True)
            canvas.drawString(lbl_s, plot.x - 16.0 - lw, br.cy - (lm.fAscent + lm.fDescent) * 0.5, lbl_font, lp)

            if show_values and bp > 0.15:
                vs = y_fmt(vals[i] * bp) if callable(y_fmt) else y_fmt.format(vals[i] * bp)
                vp = skia.Paint(Color=parse_hex(col if is_hi else theme.text_muted, ba), AntiAlias=True)
                canvas.drawString(vs, br.right + 14.0, br.cy - (vm.fAscent + vm.fDescent) * 0.5, val_font, vp)
    else:
        bottom_pad = 54.0
        top_val_pad = 40.0 if show_values else 10.0
        plot = Rect(rect.x + 12.0, rect.y + top_pad + top_val_pad, max(60.0, rect.w - 24.0), max(60.0, rect.h - top_pad - top_val_pad - bottom_pad))

        # Horizontal faint gridlines
        grid_p = skia.Paint(Color=parse_hex(theme.border, 0.40 * a), StrokeWidth=1.0, AntiAlias=True)
        for k in range(1, 5):
            gy = plot.bottom - (k / 4.0) * plot.h
            canvas.drawLine(plot.x, gy, plot.right, gy, grid_p)

        slot_w = plot.w / n
        bar_w = min(130.0, slot_w * 0.58)

        for i in range(n):
            bp = stagger(p, 0.0, i, step=0.06, dur=0.65)
            is_hi = highlight_index is None or highlight_index == i
            ba = a * (1.0 if is_hi else 0.38)
            col = bar_colors[i]

            cx = plot.x + (i + 0.5) * slot_w
            bh = max(2.0, (vals[i] / vmax) * plot.h * bp)
            br = Rect(cx - bar_w * 0.5, plot.bottom - bh, bar_w, bh)
            bar_rects.append(br)

            rad = min(12.0, bar_w * 0.25, bh * 0.45)
            rrect = _make_rrect_radii(br.to_skia(), [(rad, rad), (rad, rad), (0, 0), (0, 0)])

            if highlight_index == i:
                gp = skia.Paint(Color=parse_hex(col, 0.42 * a), AntiAlias=True)
                gp.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 10.0))
                canvas.drawRRect(rrect, gp)

            fp = skia.Paint(AntiAlias=True)
            fp.setShader(
                skia.GradientShader.MakeLinear(
                    points=[(br.x, br.y), (br.x, br.bottom)],
                    colors=[parse_hex(col, ba), parse_hex(lerp_color(col, theme.surface, 0.35), ba)],
                )
            )
            canvas.drawRRect(rrect, fp)

            # Top highlight glint
            glint = skia.Paint(Color=parse_hex("#FFFFFF", 0.28 * ba), StrokeWidth=2.0, AntiAlias=True)
            canvas.drawLine(br.x + rad * 0.5, br.y + 1.5, br.right - rad * 0.5, br.y + 1.5, glint)

            # Value label above bar
            if show_values and bp > 0.15:
                vs = y_fmt(vals[i] * bp) if callable(y_fmt) else y_fmt.format(vals[i] * bp)
                vw = float(val_font.measureText(vs))
                vp = skia.Paint(Color=parse_hex(theme.text if is_hi else theme.text_muted, ba), AntiAlias=True)
                canvas.drawString(vs, cx - vw * 0.5, br.y - 10.0 - float(vm.fDescent), val_font, vp)

            # Category label below axis
            lbl_s = str(labels[i])
            lw = float(lbl_font.measureText(lbl_s))
            lp = skia.Paint(Color=parse_hex(theme.text if is_hi else theme.text_muted, ba), AntiAlias=True)
            canvas.drawString(lbl_s, cx - lw * 0.5, plot.bottom + 14.0 - float(lm.fAscent), lbl_font, lp)

        # Baseline
        ax_p = skia.Paint(Color=parse_hex(theme.border_hi, 0.90 * a), StrokeWidth=2.0, AntiAlias=True)
        canvas.drawLine(plot.x, plot.bottom, plot.right, plot.bottom, ax_p)

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=grp,
                rect=rect,
                kind="bar_chart",
                font_size=30.0,
                group=grp,
                check_overlap=True,
                essential=True,
            )
        )
    return bar_rects


def _build_series_path(pts: list[tuple[float, float]], smooth: bool) -> skia.Path:
    path = skia.Path()
    if not pts:
        return path
    path.moveTo(pts[0][0], pts[0][1])
    if len(pts) == 1:
        return path
    if not smooth or len(pts) < 3:
        for px, py in pts[1:]:
            path.lineTo(px, py)
        return path
    # Catmull-Rom to cubic Bezier conversion for smooth curves
    n = len(pts)
    for i in range(n - 1):
        p0 = pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[min(n - 1, i + 2)]
        c1x = p1[0] + (p2[0] - p0[0]) / 6.0
        c1y = p1[1] + (p2[1] - p0[1]) / 6.0
        c2x = p2[0] - (p3[0] - p1[0]) / 6.0
        c2y = p2[1] - (p3[1] - p1[1]) / 6.0
        path.cubicTo(c1x, c1y, c2x, c2y, p2[0], p2[1])
    return path


def draw_line_plot(
    canvas: skia.Canvas,
    rect: Rect,
    series: Sequence[dict] | Sequence[tuple[float, float]],
    x_range: tuple[float, float] | None = None,
    y_range: tuple[float, float] | None = None,
    x_label: str | None = None,
    y_label: str | None = None,
    title: str | None = None,
    x_ticks: int = 5,
    y_ticks: int = 5,
    area_fill: bool = True,
    show_points: bool = False,
    show_legend: bool = True,
    smooth: bool = False,
    alpha: float = 1.0,
    progress: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    group: str | None = None,
) -> dict:
    """Draw a multi-series animated 2D line plot with gradient area fill, glow, and legend."""
    p = clamp(progress)
    a = clamp(alpha)
    grp = group or f"line_plot_{int(rect.x)}_{int(rect.y)}"

    # Normalize single-series [(x, y), ...] or list of dicts
    norm_series: list[dict] = []
    palette = theme.palette()
    if series and isinstance(series[0], (tuple, list)):
        norm_series = [{"name": "Series", "points": list(series), "color": palette[0]}]
    else:
        for i, s in enumerate(series):
            d = dict(s)
            d.setdefault("name", f"Series {i + 1}")
            d.setdefault("color", palette[i % len(palette)])
            d.setdefault("width", 3.5)
            norm_series.append(d)

    all_x = [float(pt[0]) for s in norm_series for pt in s.get("points", [])]
    all_y = [float(pt[1]) for s in norm_series for pt in s.get("points", [])]
    xr = x_range if x_range is not None else ((min(all_x), max(all_x)) if all_x else (0.0, 1.0))
    yr = y_range if y_range is not None else (_nice_range(min(all_y), max(all_y)) if all_y else (0.0, 1.0))

    axes = draw_axes_2d(
        canvas,
        rect,
        x_range=xr,
        y_range=yr,
        x_label=x_label,
        y_label=y_label,
        title=title,
        x_ticks=x_ticks,
        y_ticks=y_ticks,
        alpha=a,
        progress=min(1.0, p / 0.35) if p > 0 else 0.0,
        theme=theme,
        bboxes=bboxes,
        group=grp,
    )

    if a <= 0.001 or p <= 0.001 or not norm_series:
        return axes

    plot: Rect = axes["plot_rect"]
    to_px = axes["to_px"]
    curve_p = ease_out_cubic(p)

    canvas.save()
    canvas.clipRect(skia.Rect.MakeXYWH(plot.x - 4.0, plot.y - 8.0, plot.w + 8.0, plot.h + 12.0))

    for s in norm_series:
        pts_raw = s.get("points", [])
        if len(pts_raw) < 2:
            continue
        col = s["color"]
        sw = float(s.get("width", 3.5))
        px_pts = [to_px(float(x), float(y)) for x, y in pts_raw]
        full_path = _build_series_path(px_pts, smooth=smooth)

        pm = skia.PathMeasure(full_path, False)
        total_len = float(pm.getLength())
        if total_len < 1e-3:
            continue
        seg_len = total_len * curve_p
        seg_path = skia.Path()
        pm.getSegment(0.0, seg_len, seg_path, True)

        # Area fill clipped horizontally to current tip
        tip_pt, _ = pm.getPosTan(seg_len)
        tip_x, tip_y = float(tip_pt.x()), float(tip_pt.y())
        if area_fill:
            area = skia.Path(seg_path)
            area.lineTo(tip_x, plot.bottom)
            area.lineTo(px_pts[0][0], plot.bottom)
            area.close()
            area_p = skia.Paint(AntiAlias=True)
            area_p.setShader(
                skia.GradientShader.MakeLinear(
                    points=[(0.0, plot.y), (0.0, plot.bottom)],
                    colors=[parse_hex(col, 0.26 * a), parse_hex(col, 0.0)],
                )
            )
            canvas.drawPath(area, area_p)

        # Glow stroke
        glow_p = skia.Paint(
            Color=parse_hex(col, 0.36 * a),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=sw + 5.0,
            StrokeCap=skia.Paint.kRound_Cap,
            StrokeJoin=skia.Paint.kRound_Join,
            AntiAlias=True,
        )
        glow_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 5.0))
        canvas.drawPath(seg_path, glow_p)

        # Crisp curve stroke
        line_p = skia.Paint(
            Color=parse_hex(col, a),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=sw,
            StrokeCap=skia.Paint.kRound_Cap,
            StrokeJoin=skia.Paint.kRound_Join,
            AntiAlias=True,
        )
        if s.get("dashed"):
            line_p.setPathEffect(skia.DashPathEffect.Make([12.0, 8.0], 0.0))
        canvas.drawPath(seg_path, line_p)

        # Optional point markers
        if show_points:
            for px, py in px_pts:
                if px <= tip_x + 1.0:
                    dp = skia.Paint(Color=parse_hex(col, a), AntiAlias=True)
                    canvas.drawCircle(px, py, 5.0, dp)
                    cp = skia.Paint(Color=parse_hex(theme.bg, a), AntiAlias=True)
                    canvas.drawCircle(px, py, 2.2, cp)

        # Leading glowing beacon dot while animating (or at end)
        if p < 0.999:
            halo = skia.Paint(Color=parse_hex(col, 0.70 * a), AntiAlias=True)
            halo.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 7.0))
            canvas.drawCircle(tip_x, tip_y, 9.0, halo)
            dot = skia.Paint(Color=parse_hex("#FFFFFF", a), AntiAlias=True)
            canvas.drawCircle(tip_x, tip_y, 4.2, dot)

    canvas.restore()

    # Clean floating legend in top-right of plot when multiple series
    if show_legend and len(norm_series) > 1:
        lf = make_font(24.0, kind="sans", weight="semibold")
        lm = lf.getMetrics()
        row_h = 32.0
        max_nw = max(float(lf.measureText(str(s["name"]))) for s in norm_series)
        leg_w = max_nw + 54.0
        leg_h = len(norm_series) * row_h + 16.0
        leg_r = Rect(plot.right - leg_w - 14.0, plot.y + 12.0, leg_w, leg_h)

        lbg = skia.Paint(Color=parse_hex(theme.bg, 0.84 * a), AntiAlias=True)
        canvas.drawRoundRect(leg_r.to_skia(), 10.0, 10.0, lbg)
        lbd = skia.Paint(
            Color=parse_hex(theme.border_hi, 0.65 * a),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=1.2,
            AntiAlias=True,
        )
        canvas.drawRoundRect(leg_r.to_skia(), 10.0, 10.0, lbd)

        for i, s in enumerate(norm_series):
            ry = leg_r.y + 8.0 + (i + 0.5) * row_h
            sp = skia.Paint(Color=parse_hex(s["color"], a), StrokeWidth=4.0, StrokeCap=skia.Paint.kRound_Cap, AntiAlias=True)
            canvas.drawLine(leg_r.x + 14.0, ry, leg_r.x + 34.0, ry, sp)
            tp = skia.Paint(Color=parse_hex(theme.text, a), AntiAlias=True)
            canvas.drawString(str(s["name"]), leg_r.x + 44.0, ry - (lm.fAscent + lm.fDescent) * 0.5, lf, tp)

    return axes


def draw_stacked_bar(
    canvas: skia.Canvas,
    rect: Rect,
    categories: Sequence[str],
    series: Sequence[dict],
    title: str | None = None,
    normalize: bool = False,
    show_values: bool = True,
    show_legend: bool = True,
    horizontal: bool = False,
    alpha: float = 1.0,
    progress: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    group: str | None = None,
) -> dict:
    """Draw a vertical or horizontal stacked bar chart with legend and optional 100% normalization."""
    p = clamp(progress)
    a = clamp(alpha)
    n_cat = len(categories)
    if a <= 0.001 or n_cat == 0 or not series:
        return {"bars": []}

    grp = group or f"stacked_bar_{int(rect.x)}_{int(rect.y)}"
    palette = theme.palette()
    norm_s: list[dict] = []
    for i, s in enumerate(series):
        d = dict(s)
        d.setdefault("name", f"Part {i + 1}")
        d.setdefault("color", palette[i % len(palette)])
        d["values"] = [max(0.0, float(v)) for v in d.get("values", [])[:n_cat]]
        while len(d["values"]) < n_cat:
            d["values"].append(0.0)
        norm_s.append(d)

    totals = [sum(s["values"][c] for s in norm_s) for c in range(n_cat)]
    max_total = 100.0 if normalize else max(1e-6, max(totals) * 1.12)

    top_pad = 54.0 if title else 12.0
    if title:
        draw_text(
            canvas,
            title,
            x=rect.x,
            y=rect.y,
            max_width=rect.w,
            size=34.0,
            weight="bold",
            color=theme.text,
            alpha=a * ease_out_cubic(p),
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_title",
            group=grp,
            check_overlap=False,
        )

    legend_h = 44.0 if show_legend else 0.0
    if show_legend:
        lf = make_font(26.0, kind="sans", weight="semibold")
        lm = lf.getMetrics()
        lx = rect.x
        ly = rect.y + top_pad + 14.0
        for s in norm_s:
            sw_p = skia.Paint(Color=parse_hex(s["color"], a), AntiAlias=True)
            canvas.drawRoundRect(skia.Rect.MakeXYWH(lx, ly - 9.0, 18.0, 18.0), 4.0, 4.0, sw_p)
            tp = skia.Paint(Color=parse_hex(theme.text_muted, a), AntiAlias=True)
            name = str(s["name"])
            canvas.drawString(name, lx + 26.0, ly - (lm.fAscent + lm.fDescent) * 0.5, lf, tp)
            lx += 26.0 + float(lf.measureText(name)) + 28.0

    lbl_font = make_font(30.0, kind="sans", weight="regular")
    lm_cat = lbl_font.getMetrics()
    seg_font = make_font(24.0, kind="sans", weight="bold")
    sm = seg_font.getMetrics()

    bar_groups: list[list[Rect]] = []
    body_top = rect.y + top_pad + legend_h + 8.0

    if horizontal:
        max_lbl_w = max((float(lbl_font.measureText(str(c))) for c in categories), default=80.0)
        left_w = min(rect.w * 0.34, max_lbl_w + 24.0)
        plot = Rect(rect.x + left_w, body_top, max(60.0, rect.w - left_w - 20.0), max(60.0, rect.bottom - body_top - 12.0))
        row_gap = min(24.0, plot.h * 0.24 / max(1, n_cat))
        bar_h = max(18.0, (plot.h - row_gap * (n_cat - 1)) / n_cat)

        for c in range(n_cat):
            cp = stagger(p, 0.0, c, step=0.06, dur=0.65)
            y = plot.y + c * (bar_h + row_gap)
            tot = max(1e-6, totals[c])
            full_w = (100.0 / max_total if normalize else tot / max_total) * plot.w * cp
            outer = Rect(plot.x, y, max(2.0, full_w), bar_h)
            rad = min(10.0, bar_h * 0.32)
            clip_rr = skia.RRect.MakeRectXY(outer.to_skia(), rad, rad)

            canvas.save()
            canvas.clipRRect(clip_rr, doAntiAlias=True)
            cur_x = plot.x
            segs: list[Rect] = []
            for s in norm_s:
                v = s["values"][c]
                frac = (v / tot) if normalize else (v / max_total)
                sw = (frac * plot.w * cp) if not normalize else (frac * full_w)
                sr = Rect(cur_x, y, max(0.0, sw), bar_h)
                segs.append(sr)
                if sw > 0.5:
                    sp = skia.Paint(Color=parse_hex(s["color"], a), AntiAlias=True)
                    canvas.drawRect(sr.to_skia(), sp)
                    if show_values and sw > 58.0:
                        txt = f"{(v / tot) * 100:.0f}%" if normalize else f"{v:.0f}"
                        tw = float(seg_font.measureText(txt))
                        if tw + 12.0 < sw:
                            tp = skia.Paint(Color=parse_hex(theme.bg, 0.92 * a), AntiAlias=True)
                            canvas.drawString(txt, sr.cx - tw * 0.5, sr.cy - (sm.fAscent + sm.fDescent) * 0.5, seg_font, tp)
                cur_x += sw
            canvas.restore()
            bar_groups.append(segs)

            lbl_s = str(categories[c])
            lw = float(lbl_font.measureText(lbl_s))
            lp = skia.Paint(Color=parse_hex(theme.text, a), AntiAlias=True)
            canvas.drawString(lbl_s, plot.x - 16.0 - lw, outer.cy - (lm_cat.fAscent + lm_cat.fDescent) * 0.5, lbl_font, lp)
    else:
        bottom_pad = 54.0
        plot = Rect(rect.x + 12.0, body_top, max(60.0, rect.w - 24.0), max(60.0, rect.bottom - body_top - bottom_pad))
        slot_w = plot.w / n_cat
        bar_w = min(140.0, slot_w * 0.56)

        for c in range(n_cat):
            cp = stagger(p, 0.0, c, step=0.06, dur=0.65)
            cx = plot.x + (c + 0.5) * slot_w
            tot = max(1e-6, totals[c])
            full_h = (100.0 / max_total if normalize else tot / max_total) * plot.h * cp
            outer = Rect(cx - bar_w * 0.5, plot.bottom - full_h, bar_w, max(2.0, full_h))
            rad = min(12.0, bar_w * 0.22, full_h * 0.4)
            clip_rr = _make_rrect_radii(outer.to_skia(), [(rad, rad), (rad, rad), (0, 0), (0, 0)])

            canvas.save()
            canvas.clipRRect(clip_rr, doAntiAlias=True)
            cur_y = plot.bottom
            segs = []
            for s in norm_s:
                v = s["values"][c]
                frac = (v / tot) if normalize else (v / max_total)
                sh = (frac * plot.h * cp) if not normalize else (frac * full_h)
                sr = Rect(outer.x, cur_y - sh, bar_w, max(0.0, sh))
                segs.append(sr)
                if sh > 0.5:
                    sp = skia.Paint(Color=parse_hex(s["color"], a), AntiAlias=True)
                    canvas.drawRect(sr.to_skia(), sp)
                    if show_values and sh > 32.0:
                        txt = f"{(v / tot) * 100:.0f}%" if normalize else f"{v:.0f}"
                        tw = float(seg_font.measureText(txt))
                        if tw + 10.0 < bar_w:
                            tp = skia.Paint(Color=parse_hex(theme.bg, 0.92 * a), AntiAlias=True)
                            canvas.drawString(txt, sr.cx - tw * 0.5, sr.cy - (sm.fAscent + sm.fDescent) * 0.5, seg_font, tp)
                cur_y -= sh
            canvas.restore()
            bar_groups.append(segs)

            lbl_s = str(categories[c])
            lw = float(lbl_font.measureText(lbl_s))
            lp = skia.Paint(Color=parse_hex(theme.text, a), AntiAlias=True)
            canvas.drawString(lbl_s, cx - lw * 0.5, plot.bottom + 14.0 - float(lm_cat.fAscent), lbl_font, lp)

        ax_p = skia.Paint(Color=parse_hex(theme.border_hi, 0.90 * a), StrokeWidth=2.0, AntiAlias=True)
        canvas.drawLine(plot.x, plot.bottom, plot.right, plot.bottom, ax_p)

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=grp,
                rect=rect,
                kind="stacked_bar",
                font_size=30.0,
                group=grp,
                check_overlap=True,
                essential=True,
            )
        )
    return {"bars": bar_groups}


def draw_transform_grid(
    canvas: skia.Canvas,
    rect: Rect,
    matrix: tuple[tuple[float, float], tuple[float, float]] = ((1.35, 0.55), (-0.35, 1.15)),
    progress: float = 1.0,
    grid_range: int = 3,
    show_basis: bool = True,
    show_unit_square: bool = True,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    group: str | None = None,
) -> Rect:
    """Draw a smooth 2D linear transformation grid with animated basis vectors."""
    a = clamp(alpha)
    if a <= 0.001:
        return rect
    p = ease_out_cubic(clamp(progress))
    m00 = 1.0 + (float(matrix[0][0]) - 1.0) * p
    m01 = float(matrix[0][1]) * p
    m10 = float(matrix[1][0]) * p
    m11 = 1.0 + (float(matrix[1][1]) - 1.0) * p

    scale = min(rect.w, rect.h) / (2.0 * (grid_range + 0.8))
    cx, cy = rect.cx, rect.cy

    def to_px(x: float, y: float, transform: bool = True) -> tuple[float, float]:
        if transform:
            tx = m00 * x + m01 * y
            ty = m10 * x + m11 * y
        else:
            tx, ty = x, y
        return (cx + tx * scale, cy - ty * scale)

    canvas.save()
    canvas.clipRRect(skia.RRect.MakeRectXY(rect.to_skia(), theme.radius, theme.radius), doAntiAlias=True)

    # Background ghost grid (untransformed reference)
    ghost_p = skia.Paint(Color=parse_hex(theme.border, 0.35 * a), StrokeWidth=1.0, AntiAlias=True)
    for k in range(-grid_range, grid_range + 1):
        p0 = to_px(k, -grid_range, transform=False)
        p1 = to_px(k, grid_range, transform=False)
        canvas.drawLine(p0[0], p0[1], p1[0], p1[1], ghost_p)
        q0 = to_px(-grid_range, k, transform=False)
        q1 = to_px(grid_range, k, transform=False)
        canvas.drawLine(q0[0], q0[1], q1[0], q1[1], ghost_p)

    # Transformed grid
    for k in range(-grid_range, grid_range + 1):
        is_ax = k == 0
        gp = skia.Paint(
            Color=parse_hex(theme.text_muted if is_ax else theme.sky_muted, (0.75 if is_ax else 0.45) * a),
            StrokeWidth=2.0 if is_ax else 1.25,
            AntiAlias=True,
        )
        p0 = to_px(k, -grid_range, transform=True)
        p1 = to_px(k, grid_range, transform=True)
        canvas.drawLine(p0[0], p0[1], p1[0], p1[1], gp)
        q0 = to_px(-grid_range, k, transform=True)
        q1 = to_px(grid_range, k, transform=True)
        canvas.drawLine(q0[0], q0[1], q1[0], q1[1], gp)

    # Transformed unit square fill
    if show_unit_square:
        sq = skia.Path()
        pts = [to_px(0, 0), to_px(1, 0), to_px(1, 1), to_px(0, 1)]
        sq.moveTo(*pts[0])
        for pt in pts[1:]:
            sq.lineTo(*pt)
        sq.close()
        canvas.drawPath(sq, skia.Paint(Color=parse_hex(theme.sky, 0.22 * a), AntiAlias=True))
        canvas.drawPath(
            sq,
            skia.Paint(Color=parse_hex(theme.sky, 0.72 * a), Style=skia.Paint.kStroke_Style, StrokeWidth=1.8, AntiAlias=True),
        )

    # Basis vectors i_hat (Sky) and j_hat (Sunlight)
    if show_basis:
        origin = to_px(0, 0)
        lbl_font = make_font(30.0, weight="bold")
        for vec, col, vlbl in (((1.0, 0.0), theme.sky, "i"), ((0.0, 1.0), theme.amber, "j")):
            tip = to_px(vec[0], vec[1])
            vp = skia.Paint(
                Color=parse_hex(col, a),
                Style=skia.Paint.kStroke_Style,
                StrokeWidth=3.6,
                StrokeCap=skia.Paint.kRound_Cap,
                AntiAlias=True,
            )
            canvas.drawLine(origin[0], origin[1], tip[0], tip[1], vp)
            ang = math.atan2(tip[1] - origin[1], tip[0] - origin[0])
            hs = 13.0
            hd = skia.Path()
            hd.moveTo(tip[0], tip[1])
            hd.lineTo(tip[0] - hs * math.cos(ang - 0.42), tip[1] - hs * math.sin(ang - 0.42))
            hd.lineTo(tip[0] - hs * math.cos(ang + 0.42), tip[1] - hs * math.sin(ang + 0.42))
            hd.close()
            canvas.drawPath(hd, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
            lx = tip[0] + 18.0 * math.cos(ang) - 6.0
            ly = tip[1] + 18.0 * math.sin(ang) + 9.0
            canvas.drawString(vlbl, lx, ly, lbl_font, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
        canvas.drawCircle(origin[0], origin[1], 4.5, skia.Paint(Color=parse_hex(theme.text, a), AntiAlias=True))

    canvas.restore()

    if bboxes is not None:
        grp = group or f"transform_grid_{int(rect.x)}_{int(rect.y)}"
        bboxes.add(
            BBoxRecord(
                label=grp,
                rect=rect,
                kind="plot",
                font_size=None,
                group=grp,
                check_overlap=True,
                essential=True,
            )
        )
    return rect

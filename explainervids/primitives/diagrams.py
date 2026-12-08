"""Diagram nodes, animated arrows with flowing packets, and flow diagram layouts."""

from __future__ import annotations

import math
from typing import Sequence

import skia

from explainervids.core.easing import clamp, ease_out_cubic, stagger
from explainervids.core.layout import BBoxCollector, BBoxRecord, Rect
from explainervids.primitives.text import draw_text, wrap_text
from explainervids.theme import DEFAULT_THEME, Theme, lerp_color, make_font, parse_hex


def _anchor_point(a: Rect | tuple[float, float], b: Rect | tuple[float, float], gap: float = 6.0) -> tuple[float, float]:
    """Choose the cleanest anchor point on `a` facing `b`."""
    if not isinstance(a, Rect):
        return (float(a[0]), float(a[1]))
    bx, by = (b.cx, b.cy) if isinstance(b, Rect) else (float(b[0]), float(b[1]))
    dx = bx - a.cx
    dy = by - a.cy
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return a.center
    # Compare normalized direction against rect aspect ratio
    hw = max(1.0, a.w * 0.5)
    hh = max(1.0, a.h * 0.5)
    if abs(dx) / hw >= abs(dy) / hh:
        if dx >= 0.0:
            return (a.right + gap, a.cy)
        return (a.left - gap, a.cy)
    if dy >= 0.0:
        return (a.cx, a.bottom + gap)
    return (a.cx, a.top - gap)


def draw_node(
    canvas: skia.Canvas,
    rect: Rect,
    title: str,
    subtitle: str | None = None,
    icon: str | None = None,
    accent: str | int | None = None,
    fill: str | int | None = None,
    active: float = 0.0,
    alpha: float = 1.0,
    progress: float = 1.0,
    shape: str = "rounded",
    title_size: float = 32.0,
    subtitle_size: float = 30.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str | None = None,
    group: str | None = None,
    essential: bool = True,
) -> Rect:
    """Draw an architecture/flow node with active glow state and centered typography."""
    p = clamp(progress)
    e = ease_out_cubic(p)
    a = clamp(alpha) * e
    if a <= 0.001:
        return rect

    act = clamp(active)
    acc = accent if accent is not None else theme.blue
    grp = group or label or f"node_{title[:18]}"

    # Gentle scale-in on entrance
    scale = 0.92 + 0.08 * e
    w = rect.w * scale
    h = rect.h * scale
    r_draw = Rect(rect.cx - w * 0.5, rect.cy - h * 0.5, w, h)

    # Build shape path
    path = skia.Path()
    if shape == "circle":
        rad = min(r_draw.w, r_draw.h) * 0.5
        path.addCircle(r_draw.cx, r_draw.cy, rad)
    elif shape == "diamond":
        path.moveTo(r_draw.cx, r_draw.top)
        path.lineTo(r_draw.right, r_draw.cy)
        path.lineTo(r_draw.cx, r_draw.bottom)
        path.lineTo(r_draw.left, r_draw.cy)
        path.close()
    elif shape == "pill":
        rad = min(r_draw.w, r_draw.h) * 0.5
        path.addRRect(skia.RRect.MakeRectXY(r_draw.to_skia(), rad, rad))
    else:
        rad = min(theme.radius, r_draw.h * 0.32)
        path.addRRect(skia.RRect.MakeRectXY(r_draw.to_skia(), rad, rad))

    # Active outer glow
    if act > 0.02:
        glow_p = skia.Paint(
            Color=parse_hex(acc, 0.42 * act * a),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=8.0,
            AntiAlias=True,
        )
        glow_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 12.0))
        canvas.drawPath(path, glow_p)

    # Surface fill
    fill_p = skia.Paint(AntiAlias=True)
    if fill is not None:
        fill_p.setColor(parse_hex(fill, a))
    else:
        base_top = lerp_color(theme.surface_hi, acc, 0.10 + 0.16 * act)
        base_bot = lerp_color(theme.surface, acc, 0.04 + 0.10 * act)
        fill_p.setShader(
            skia.GradientShader.MakeLinear(
                points=[(r_draw.x, r_draw.y), (r_draw.x, r_draw.bottom)],
                colors=[parse_hex(base_top, 0.96 * a), parse_hex(base_bot, 0.96 * a)],
            )
        )
    fill_p.setImageFilter(
        skia.ImageFilters.DropShadow(0.0, 6.0, 12.0, 12.0, parse_hex("#000000", 0.42 * a))
    )
    canvas.drawPath(path, fill_p)

    # Crisp border
    border_col = lerp_color(theme.border_hi, acc, 0.55 + 0.45 * act)
    border_p = skia.Paint(
        Color=parse_hex(border_col, (0.85 + 0.15 * act) * a),
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=2.0 + 1.4 * act,
        AntiAlias=True,
    )
    canvas.drawPath(path, border_p)

    # Centered title + optional subtitle
    inner = r_draw.inset(18.0, 12.0)
    full_title = f"{icon} {title}" if icon else title
    title_lines = wrap_text(full_title, max(40.0, inner.w), size=title_size, weight="bold")
    title_step = title_size * 1.22
    title_h = len(title_lines) * title_step

    sub_lines: list[str] = []
    sub_h = 0.0
    gap_h = 0.0
    if subtitle:
        sub_lines = wrap_text(subtitle, max(40.0, inner.w), size=subtitle_size, weight="regular")
        sub_h = len(sub_lines) * (subtitle_size * 1.24)
        gap_h = 6.0

    block_h = title_h + gap_h + sub_h
    start_y = r_draw.cy - block_h * 0.5

    draw_text(
        canvas,
        "\n".join(title_lines),
        x=inner.x,
        y=start_y,
        max_width=inner.w,
        size=title_size,
        weight="bold",
        color=theme.text,
        align="center",
        line_height=1.22,
        alpha=a,
        theme=theme,
        bboxes=bboxes,
        label=f"{grp}_title",
        group=grp,
        essential=essential,
        check_overlap=False,
    )

    if subtitle and sub_lines:
        draw_text(
            canvas,
            "\n".join(sub_lines),
            x=inner.x,
            y=start_y + title_h + gap_h,
            max_width=inner.w,
            size=subtitle_size,
            weight="regular",
            color=lerp_color(theme.text_muted, acc, 0.25 * act),
            align="center",
            line_height=1.24,
            alpha=a * 0.94,
            theme=theme,
            bboxes=bboxes,
            label=f"{grp}_subtitle",
            group=grp,
            essential=essential,
            check_overlap=False,
        )

    if bboxes is not None:
        bboxes.add(
            BBoxRecord(
                label=label or grp,
                rect=r_draw,
                kind="node",
                font_size=None,
                group=grp,
                check_overlap=True,
                essential=essential,
            )
        )
    return r_draw


def _draw_arrowhead(
    canvas: skia.Canvas,
    tip_x: float,
    tip_y: float,
    dir_x: float,
    dir_y: float,
    size: float,
    color: int,
) -> None:
    mag = math.hypot(dir_x, dir_y)
    if mag < 1e-6 or size <= 0.5:
        return
    ux, uy = dir_x / mag, dir_y / mag
    px, py = -uy, ux
    base_x = tip_x - ux * size
    base_y = tip_y - uy * size
    wing = size * 0.52

    head = skia.Path()
    head.moveTo(tip_x, tip_y)
    head.lineTo(base_x + px * wing, base_y + py * wing)
    head.lineTo(tip_x - ux * (size * 0.72), tip_y - uy * (size * 0.72))
    head.lineTo(base_x - px * wing, base_y - py * wing)
    head.close()

    paint = skia.Paint(Color=color, Style=skia.Paint.kFill_Style, AntiAlias=True)
    canvas.drawPath(head, paint)


def _build_arrow_path(
    p0: tuple[float, float],
    p1: tuple[float, float],
    style: str,
    curve: float,
) -> skia.Path:
    x0, y0 = p0
    x1, y1 = p1
    path = skia.Path()
    path.moveTo(x0, y0)
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-3:
        path.lineTo(x1, y1)
        return path

    if style == "curved":
        nx, ny = -dy / dist, dx / dist
        cx = (x0 + x1) * 0.5 + nx * dist * curve
        cy = (y0 + y1) * 0.5 + ny * dist * curve
        path.quadTo(cx, cy, x1, y1)
    elif style in ("elbow", "orthogonal"):
        r = min(18.0, abs(dx) * 0.25, abs(dy) * 0.25)
        if abs(dx) >= abs(dy):
            mx = (x0 + x1) * 0.5
            sx = 1.0 if x1 >= x0 else -1.0
            sy = 1.0 if y1 >= y0 else -1.0
            if r >= 2.0 and abs(dy) >= 4.0:
                path.lineTo(mx - sx * r, y0)
                path.quadTo(mx, y0, mx, y0 + sy * r)
                path.lineTo(mx, y1 - sy * r)
                path.quadTo(mx, y1, mx + sx * r, y1)
                path.lineTo(x1, y1)
            else:
                path.lineTo(mx, y0)
                path.lineTo(mx, y1)
                path.lineTo(x1, y1)
        else:
            my = (y0 + y1) * 0.5
            sx = 1.0 if x1 >= x0 else -1.0
            sy = 1.0 if y1 >= y0 else -1.0
            if r >= 2.0 and abs(dx) >= 4.0:
                path.lineTo(x0, my - sy * r)
                path.quadTo(x0, my, x0 + sx * r, my)
                path.lineTo(x1 - sx * r, my)
                path.quadTo(x1, my, x1, my + sy * r)
                path.lineTo(x1, y1)
            else:
                path.lineTo(x0, my)
                path.lineTo(x1, my)
                path.lineTo(x1, y1)
    else:
        path.lineTo(x1, y1)
    return path


def draw_arrow(
    canvas: skia.Canvas,
    start: Rect | tuple[float, float],
    end: Rect | tuple[float, float],
    color: str | int | None = None,
    width: float = 3.5,
    style: str = "straight",
    curve: float = 0.22,
    dashed: bool = False,
    dash: tuple[float, float] = (12.0, 8.0),
    progress: float = 1.0,
    head_size: float = 15.0,
    both_heads: bool = False,
    label: str | None = None,
    label_size: float = 30.0,
    label_offset: tuple[float, float] = (0.0, -24.0),
    packets: Sequence[float] | None = None,
    packet_color: str | int | None = None,
    packet_radius: float = 6.5,
    glow: bool = True,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    bbox_label: str | None = None,
    group: str | None = None,
) -> skia.Path:
    """Draw a straight, curved, or elbow arrow with animated draw-on and glowing data packets."""
    p = clamp(progress)
    a = clamp(alpha)
    p0 = _anchor_point(start, end)
    p1 = _anchor_point(end, start)
    full_path = _build_arrow_path(p0, p1, style=style, curve=curve)

    if a <= 0.001 or p <= 0.001:
        return full_path

    col = color if color is not None else theme.blue
    pm = skia.PathMeasure(full_path, False)
    total_len = float(pm.getLength())
    if total_len < 1e-3:
        return full_path

    drawn_len = total_len * p
    trim_end = max(0.0, drawn_len - head_size * 0.55)
    trim_start = head_size * 0.55 if (both_heads and drawn_len > head_size * 1.5) else 0.0

    seg = skia.Path()
    if trim_end > trim_start + 0.5:
        pm.getSegment(trim_start, trim_end, seg, True)
    else:
        pm.getSegment(0.0, drawn_len, seg, True)

    # Soft glow under stroke
    if glow:
        glow_p = skia.Paint(
            Color=parse_hex(col, 0.34 * a),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=width + 5.0,
            StrokeCap=skia.Paint.kRound_Cap,
            StrokeJoin=skia.Paint.kRound_Join,
            AntiAlias=True,
        )
        glow_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 5.0))
        canvas.drawPath(seg, glow_p)

    stroke_p = skia.Paint(
        Color=parse_hex(col, a),
        Style=skia.Paint.kStroke_Style,
        StrokeWidth=width,
        StrokeCap=skia.Paint.kRound_Cap,
        StrokeJoin=skia.Paint.kRound_Join,
        AntiAlias=True,
    )
    if dashed:
        stroke_p.setPathEffect(skia.DashPathEffect.Make([float(dash[0]), float(dash[1])], 0.0))
    canvas.drawPath(seg, stroke_p)

    # Arrowhead at leading tip
    head_scale = clamp(p / 0.25)
    pos_end, tan_end = pm.getPosTan(drawn_len)
    _draw_arrowhead(
        canvas,
        float(pos_end.x()),
        float(pos_end.y()),
        float(tan_end.x()),
        float(tan_end.y()),
        head_size * head_scale,
        parse_hex(col, a),
    )

    if both_heads:
        pos_start, tan_start = pm.getPosTan(0.0)
        _draw_arrowhead(
            canvas,
            float(pos_start.x()),
            float(pos_start.y()),
            -float(tan_start.x()),
            -float(tan_start.y()),
            head_size * head_scale,
            parse_hex(col, a),
        )

    # Animated glowing energy packets traveling along the curve
    if packets and p > 0.25:
        pcol = packet_color if packet_color is not None else theme.cyan
        for raw_u in packets:
            u = float(raw_u) % 1.0
            d = u * drawn_len
            edge_fade = min(1.0, u / 0.08, (1.0 - u) / 0.08)
            pa = a * edge_fade
            if pa <= 0.01:
                continue
            # Comet tail behind packet
            tail_len = min(d, 38.0)
            if tail_len > 2.0:
                tail_path = skia.Path()
                pm.getSegment(max(0.0, d - tail_len), d, tail_path, True)
                tail_p = skia.Paint(
                    Color=parse_hex(pcol, 0.55 * pa),
                    Style=skia.Paint.kStroke_Style,
                    StrokeWidth=packet_radius * 1.15,
                    StrokeCap=skia.Paint.kRound_Cap,
                    AntiAlias=True,
                )
                tail_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 4.0))
                canvas.drawPath(tail_path, tail_p)

            pt, _ = pm.getPosTan(d)
            px, py = float(pt.x()), float(pt.y())
            halo_p = skia.Paint(Color=parse_hex(pcol, 0.72 * pa), AntiAlias=True)
            halo_p.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 7.0))
            canvas.drawCircle(px, py, packet_radius * 1.5, halo_p)

            orb_p = skia.Paint(Color=parse_hex(pcol, pa), AntiAlias=True)
            canvas.drawCircle(px, py, packet_radius, orb_p)

            core_p = skia.Paint(Color=parse_hex("#FFFFFF", 0.95 * pa), AntiAlias=True)
            canvas.drawCircle(px, py, packet_radius * 0.48, core_p)

    # Optional label pill near midpoint
    if label and p > 0.4:
        la = a * clamp((p - 0.4) / 0.35)
        mid_pt, _ = pm.getPosTan(total_len * 0.5)
        lx = float(mid_pt.x()) + float(label_offset[0])
        ly = float(mid_pt.y()) + float(label_offset[1])
        lf = make_font(label_size, kind="sans", weight="semibold")
        lm = lf.getMetrics()
        tw = float(lf.measureText(label))
        th = float(lm.fDescent - lm.fAscent)
        pill_r = Rect(lx - tw * 0.5 - 12.0, ly - th * 0.5 - 5.0, tw + 24.0, th + 10.0)
        bg_p = skia.Paint(Color=parse_hex(theme.bg, 0.88 * la), AntiAlias=True)
        canvas.drawRoundRect(pill_r.to_skia(), pill_r.h * 0.5, pill_r.h * 0.5, bg_p)
        bd_p = skia.Paint(
            Color=parse_hex(col, 0.45 * la),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=1.2,
            AntiAlias=True,
        )
        canvas.drawRoundRect(pill_r.to_skia(), pill_r.h * 0.5, pill_r.h * 0.5, bd_p)
        tp = skia.Paint(Color=parse_hex(theme.text, la), AntiAlias=True)
        canvas.drawString(label, lx - tw * 0.5, ly - (lm.fAscent + lm.fDescent) * 0.5, lf, tp)

        if bboxes is not None:
            bboxes.add(
                BBoxRecord(
                    label=bbox_label or f"arrow_label:{label[:18]}",
                    rect=pill_r,
                    kind="text",
                    font_size=float(label_size),
                    group=group,
                    check_overlap=True,
                    essential=True,
                )
            )

    return full_path


def draw_flow_diagram(
    canvas: skia.Canvas,
    rect: Rect,
    nodes: Sequence[dict | str],
    edges: Sequence[dict | tuple[str, str]] | None = None,
    direction: str = "horizontal",
    gap: float = 72.0,
    active_node: str | int | None = None,
    t: float = 0.0,
    progress: float = 1.0,
    packets: bool = False,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    group: str | None = None,
) -> dict[str, Rect]:
    """Lay out and draw a clean non-overlapping pipeline/architecture flow diagram."""
    norm_nodes: list[dict] = []
    palette = theme.palette()
    for i, item in enumerate(nodes):
        if isinstance(item, str):
            norm_nodes.append({"id": item, "title": item, "accent": palette[i % len(palette)]})
        else:
            d = dict(item)
            d.setdefault("id", d.get("title", f"n{i}"))
            d.setdefault("title", str(d["id"]))
            d.setdefault("accent", palette[i % len(palette)])
            norm_nodes.append(d)

    if not norm_nodes:
        return {}

    weights = [float(n.get("weight", 1.0)) for n in norm_nodes]
    if direction == "vertical":
        slots = rect.split_v(weights, gap=gap)
    else:
        slots = rect.split_h(weights, gap=gap)

    node_rects: dict[str, Rect] = {}
    n_count = len(norm_nodes)

    for i, (nd, slot) in enumerate(zip(norm_nodes, slots)):
        nid = str(nd["id"])
        step = 0.45 / max(1, n_count)
        np_prog = stagger(progress, 0.0, i, step=step, dur=max(0.35, 1.0 - step * (n_count - 1)))
        is_act = (active_node == nid) or (isinstance(active_node, int) and active_node == i)
        drawn = draw_node(
            canvas,
            slot,
            title=str(nd["title"]),
            subtitle=nd.get("subtitle"),
            icon=nd.get("icon"),
            accent=nd.get("accent"),
            active=1.0 if is_act else float(nd.get("active", 0.0)),
            progress=np_prog,
            shape=str(nd.get("shape", "rounded")),
            title_size=float(nd.get("title_size", 32.0)),
            subtitle_size=float(nd.get("subtitle_size", 30.0)),
            theme=theme,
            bboxes=bboxes,
            label=f"flow_node_{nid}",
            group=group or f"flow_node_{nid}",
        )
        node_rects[nid] = drawn

    # Build edge list
    edge_specs: list[dict] = []
    if edges is None:
        for i in range(n_count - 1):
            edge_specs.append({"src": str(norm_nodes[i]["id"]), "dst": str(norm_nodes[i + 1]["id"])})
    else:
        for e in edges:
            if isinstance(e, tuple):
                edge_specs.append({"src": str(e[0]), "dst": str(e[1])})
            else:
                edge_specs.append(dict(e))

    for idx, ed in enumerate(edge_specs):
        src_id = str(ed["src"])
        dst_id = str(ed["dst"])
        if src_id not in node_rects or dst_id not in node_rects:
            continue
        e_prog = stagger(progress, 0.18, idx, step=0.10, dur=0.45)
        pkt = [(t * 0.55 + k * 0.5 + idx * 0.17) % 1.0 for k in range(2)] if packets else ed.get("packets")
        draw_arrow(
            canvas,
            node_rects[src_id],
            node_rects[dst_id],
            color=ed.get("color", theme.cyan),
            style=str(ed.get("style", "straight")),
            curve=float(ed.get("curve", 0.22)),
            dashed=bool(ed.get("dashed", False)),
            progress=e_prog,
            label=ed.get("label"),
            packets=pkt,
            theme=theme,
            bboxes=bboxes,
            group=group,
        )

    return node_rects

"""S03: Minimalist 2x3 gallery where every visual explains a real concept with consistent units."""

from __future__ import annotations

import math

import skia

from explainervids.core.layout import BBoxCollector, Rect, SAFE_RECT
from explainervids.core.scene import Scene, SceneContext
from explainervids.primitives.diagrams import draw_arrow
from explainervids.primitives.plots import draw_bar_chart, draw_line_plot, draw_transform_grid
from explainervids.primitives.shaders import ShaderLayer
from explainervids.primitives.shapes import draw_bg, draw_card, draw_focus_ring
from explainervids.primitives.text import draw_equation, draw_text, draw_title
from explainervids.theme import parse_hex

SCENE_ID = "S03"


def _draw_airplane_side(
    canvas: skia.Canvas,
    cx: float,
    cy: float,
    length: float,
    pitch_deg: float,
    color: str,
    accent: str,
    alpha: float,
) -> None:
    """Draw a cleanly proportioned side-profile aircraft (fuselage ~7:1 + horizontal stabilizer)."""
    if alpha <= 0.01:
        return
    s = length / 100.0
    canvas.save()
    canvas.translate(cx, cy)
    canvas.rotate(-pitch_deg)

    body = skia.Path()
    body.moveTo(-48 * s, -2.5 * s)
    body.lineTo(30 * s, -6.5 * s)
    body.quadTo(48 * s, -6.5 * s, 52 * s, 0.0)
    body.quadTo(48 * s, 6.5 * s, 28 * s, 6.5 * s)
    body.lineTo(-44 * s, 3.8 * s)
    body.lineTo(-50 * s, -0.5 * s)
    body.close()

    tail = skia.Path()
    tail.moveTo(-46 * s, -2.0 * s)
    tail.lineTo(-33 * s, -2.0 * s)
    tail.lineTo(-43 * s, -18.5 * s)
    tail.lineTo(-49 * s, -18.5 * s)
    tail.close()

    hstab = skia.Path()
    hstab.moveTo(-46 * s, 0.5 * s)
    hstab.lineTo(-34 * s, 0.5 * s)
    hstab.lineTo(-39 * s, 4.5 * s)
    hstab.lineTo(-48 * s, 4.5 * s)
    hstab.close()

    wing = skia.Path()
    wing.moveTo(11 * s, 1.5 * s)
    wing.lineTo(-10 * s, 1.5 * s)
    wing.lineTo(-18 * s, 9.5 * s)
    wing.lineTo(-3 * s, 9.5 * s)
    wing.close()

    fill_p = skia.Paint(Color=parse_hex(color, alpha), AntiAlias=True)
    canvas.drawPath(tail, fill_p)
    canvas.drawPath(body, fill_p)
    canvas.drawPath(hstab, skia.Paint(Color=parse_hex(accent, 0.85 * alpha), AntiAlias=True))
    canvas.drawPath(wing, skia.Paint(Color=parse_hex(accent, alpha), AntiAlias=True))

    glass = skia.Path()
    glass.moveTo(33 * s, -4.8 * s)
    glass.lineTo(43 * s, -3.5 * s)
    glass.lineTo(40 * s, -0.8 * s)
    glass.lineTo(32 * s, -1.2 * s)
    glass.close()
    canvas.drawPath(glass, skia.Paint(Color=parse_hex("#141414", 0.85 * alpha), AntiAlias=True))
    canvas.restore()


# Physical thermal boundary-layer shader anchored to a recognizable NACA airfoil cross-section
_AIRFOIL_HEAT_SKSL = """
uniform float2 u_origin;
uniform float2 u_res;
uniform float u_time;

half4 main(float2 p) {
    float2 uv = (p - u_origin) / max(u_res, float2(1.0));
    // Airfoil leading edge near (0.28, 0.52), trailing edge near (0.78, 0.54)
    float2 le = float2(0.26, 0.52);
    float dx = uv.x - le.x;
    float dy = uv.y - (le.y + 0.03 * clamp(dx * 2.0, 0.0, 1.0));
    // Leading-edge stagnation heating + downstream thermal wake
    float stag = exp(-((dx * dx * 38.0) + (dy * dy * 42.0))) * 0.96;
    float wake_x = smoothstep(-0.04, 0.08, dx) * exp(-max(0.0, dx) * 2.1);
    float ripple = 0.015 * sin(uv.x * 16.0 - u_time * 3.0);
    float wake = wake_x * exp(-((dy - ripple) * (dy - ripple) * 22.0)) * 0.62;
    float temp = clamp(stag + wake, 0.0, 1.0);

    // Physical temperature ramp: Deep Sky -> Sky -> Sunlight -> Coral
    half3 cold = half3(0.08, 0.17, 0.21);
    half3 sky  = half3(0.43, 0.68, 0.75);
    half3 warm = half3(0.95, 0.75, 0.44);
    half3 hot  = half3(0.91, 0.37, 0.31);

    half3 col = temp < 0.35
        ? mix(cold, sky, half(temp / 0.35))
        : (temp < 0.70
            ? mix(sky, warm, half((temp - 0.35) / 0.35))
            : mix(warm, hot, half((temp - 0.70) / 0.30)));

    float rings = abs(fract(temp * 5.0) - 0.5);
    float contour = smoothstep(0.05, 0.01, rings);
    col = mix(col, half3(0.96, 0.96, 0.95), half(contour * 0.28));
    return half4(col, 1.0);
}
"""


def _draw_airfoil_silhouette(canvas: skia.Canvas, rect: Rect, alpha: float, th) -> None:
    """Draw a recognizable cambered NACA airfoil profile matching the heat-field shader."""
    x0 = rect.x + rect.w * 0.27
    x1 = rect.x + rect.w * 0.78
    cy = rect.y + rect.h * 0.52
    chord = x1 - x0
    foil = skia.Path()
    foil.moveTo(x0, cy)
    foil.cubicTo(
        x0 + chord * 0.04, cy - chord * 0.14,
        x0 + chord * 0.38, cy - chord * 0.14,
        x1, cy + chord * 0.02,
    )
    foil.cubicTo(
        x0 + chord * 0.45, cy + chord * 0.06,
        x0 + chord * 0.08, cy + chord * 0.09,
        x0, cy,
    )
    foil.close()
    canvas.drawPath(foil, skia.Paint(Color=parse_hex(th.bg, 0.95 * alpha), AntiAlias=True))
    canvas.drawPath(
        foil,
        skia.Paint(Color=parse_hex(th.text, 0.9 * alpha), Style=skia.Paint.kStroke_Style, StrokeWidth=2.0, AntiAlias=True),
    )


def build_scene(ctx: SceneContext) -> Scene:
    scene = Scene(ctx, continuous=True)
    heat_shader = ShaderLayer(_AIRFOIL_HEAT_SKSL)

    def render(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        th = ctx.theme
        draw_bg(canvas, theme=th, style="radial", grid=False, vignette=True)

        p_hdr = ctx.progress(t, "s03.1", dur=0.5)
        draw_title(
            canvas,
            "Visuals that explain",
            y=108.0,
            progress=p_hdr,
            alpha=p_hdr,
            theme=th,
            bboxes=bboxes,
            group="s03_hdr",
        )

        grid_area = Rect(SAFE_RECT.x, 214.0, SAFE_RECT.w, 720.0)
        cells = grid_area.grid(2, 3, gap_x=26.0, gap_y=24.0)
        flat_cells = [cells[0][0], cells[0][1], cells[0][2], cells[1][0], cells[1][1], cells[1][2]]

        s2_start = ctx.at("s03.2")
        s2_end = ctx.end_of("s03.2")
        if t < s2_start:
            active_tile = -1
        else:
            frac = min(0.999, max(0.0, (t - s2_start) / max(0.5, s2_end - s2_start)))
            active_tile = int(frac * 6)

        titles = ["Space", "Data", "Compare", "Real shapes", "Math", "Heat"]

        for idx, (cell, tname) in enumerate(zip(flat_cells, titles)):
            pr = ctx.progress(t, "s03.1", dur=0.5, offset=0.1 * idx)
            is_hi = idx == active_tile
            draw_card(
                canvas,
                cell,
                fill=th.surface_hi if is_hi else th.surface,
                border=th.sky if is_hi else th.border,
                alpha=pr,
                progress=pr,
                theme=th,
                bboxes=bboxes,
                label=f"s03_tile_{idx}",
                group=f"s03_t{idx}",
                check_overlap=False,
            )
            draw_text(
                canvas,
                tname,
                x=cell.x + 20.0,
                y=cell.y + 16.0,
                max_width=cell.w - 40.0,
                size=31.0,
                weight="semibold",
                color=th.sky if is_hi else th.text,
                alpha=pr,
                theme=th,
                bboxes=bboxes,
                label=f"s03_ttl_{idx}",
                group=f"s03_t{idx}",
                check_overlap=False,
            )

            art = Rect(cell.x + 18.0, cell.y + 62.0, cell.w - 36.0, cell.h - 78.0)

            if idx == 0:
                morph = 0.5 - 0.5 * math.cos(t * 1.15)
                draw_transform_grid(
                    canvas,
                    art,
                    matrix=((1.32, 0.58), (-0.34, 1.12)),
                    progress=morph,
                    grid_range=3,
                    alpha=pr,
                    theme=th,
                    group=f"s03_t{idx}",
                )
            elif idx == 1:
                xs = [i * 2.0 for i in range(13)]
                phase = t * 0.8
                ys1 = [14.0 + 4.8 * math.sin(x * 0.25 + phase * 0.35) + 0.30 * x for x in xs]
                ys2 = [12.5 + 4.2 * math.sin(x * 0.25 + phase * 0.35 - 0.25) + 0.26 * x for x in xs]
                draw_line_plot(
                    canvas,
                    Rect(art.x, art.y + 28.0, art.w, art.h - 28.0),
                    series=[
                        {"name": "Forecast", "points": list(zip(xs, ys1)), "color": th.sky},
                        {"name": "Actual", "points": list(zip(xs, ys2)), "color": th.green},
                    ],
                    x_range=(0.0, 24.0),
                    y_range=(0.0, 30.0),
                    x_label="Hours",
                    y_label="°C",
                    x_ticks=3,
                    y_ticks=3,
                    area_fill=True,
                    show_points=False,
                    show_legend=False,
                    smooth=True,
                    alpha=pr,
                    progress=min(1.0, pr * 1.25),
                    theme=th,
                    group=f"s03_t{idx}",
                )
                # Direct top key (never overlaps plotted curves!)
                draw_text(canvas, "Forecast", x=art.x + 70.0, y=art.y - 4.0, size=30.0, color=th.sky, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)
                draw_text(canvas, "Actual", x=art.x + 240.0, y=art.y - 4.0, size=30.0, color=th.green, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)
            elif idx == 2:
                grow = min(1.0, ctx.progress(t, "s03.1", dur=1.2, offset=0.4))
                draw_bar_chart(
                    canvas,
                    art.inset(4.0, 4.0),
                    labels=["Web", "CPU", "GPU"],
                    values=[15.0, 64.0, 132.0],
                    colors=[th.coral, th.amber, th.green],
                    y_max=160.0,
                    y_fmt="{:.0f} fps",
                    horizontal=True,
                    highlight_index=2,
                    alpha=pr,
                    progress=grow,
                    theme=th,
                    group=f"s03_t{idx}",
                )
            elif idx == 3:
                cx, cy = art.cx, art.cy
                pitch = 3.5 * math.sin(t * 1.6)
                _draw_airplane_side(canvas, cx, cy, length=206.0, pitch_deg=pitch, color=th.text, accent=th.sky, alpha=pr)
                # All 4 real aerodynamic forces: Lift, Weight, Thrust, Drag
                draw_arrow(canvas, (cx, cy - 16.0), (cx, art.y + 10.0), color=th.sky, width=3.2, head_size=12.0, glow=False, alpha=pr, theme=th, group=f"s03_t{idx}")
                draw_arrow(canvas, (cx, cy + 16.0), (cx, art.bottom - 10.0), color=th.amber, width=3.2, head_size=12.0, glow=False, alpha=pr, theme=th, group=f"s03_t{idx}")
                draw_arrow(canvas, (cx + 110.0, cy), (art.right - 12.0, cy), color=th.green, width=3.2, head_size=12.0, glow=False, alpha=pr, theme=th, group=f"s03_t{idx}")
                draw_arrow(canvas, (cx - 110.0, cy), (art.x + 12.0, cy), color=th.coral, width=3.2, head_size=12.0, glow=False, alpha=pr, theme=th, group=f"s03_t{idx}")
                draw_text(canvas, "Lift", x=cx + 14.0, y=art.y + 4.0, size=30.0, weight="medium", color=th.sky, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)
                draw_text(canvas, "Weight", x=cx + 14.0, y=art.bottom - 40.0, size=30.0, weight="medium", color=th.amber, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)
                draw_text(canvas, "Drag", x=art.x + 12.0, y=cy + 14.0, size=30.0, weight="medium", color=th.coral, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)
                draw_text(canvas, "Thrust", x=art.right - 110.0, y=cy + 14.0, size=30.0, weight="medium", color=th.green, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)
            elif idx == 4:
                draw_equation(
                    canvas,
                    "T = T_{draw} + T_{copy}",
                    rect=Rect(art.x, art.y + 24.0, art.w, 96.0),
                    size=42.0,
                    highlight={"T_{draw}": th.sky, "T_{copy}": th.coral},
                    pill=True,
                    alpha=pr,
                    progress=pr,
                    theme=th,
                    group=f"s03_t{idx}",
                )
                draw_equation(
                    canvas,
                    "132 fps / 15 fps ≈ 8.8x",
                    rect=Rect(art.x, art.y + 142.0, art.w, 88.0),
                    size=36.0,
                    highlight={"8.8x": th.green},
                    pill=False,
                    alpha=pr,
                    progress=pr,
                    theme=th,
                    group=f"s03_t{idx}",
                )
            else:
                field_r = Rect(art.x, art.y, art.w, art.h - 48.0)
                heat_shader.draw(canvas, field_r, t, alpha=0.96 * pr, radius=10.0)
                _draw_airfoil_silhouette(canvas, field_r, pr, th)
                canvas.drawRoundRect(
                    field_r.to_skia(), 10.0, 10.0,
                    skia.Paint(Color=parse_hex(th.border_hi, 0.7 * pr), Style=skia.Paint.kStroke_Style, StrokeWidth=1.0, AntiAlias=True),
                )
                cb = Rect(art.x + 86.0, field_r.bottom + 16.0, art.w - 178.0, 14.0)
                cb_p = skia.Paint(AntiAlias=True)
                cb_p.setShader(
                    skia.GradientShader.MakeLinear(
                        points=[(cb.x, cb.cy), (cb.right, cb.cy)],
                        colors=[parse_hex(th.sky_deep, pr), parse_hex(th.sky, pr), parse_hex(th.amber, pr), parse_hex(th.red, pr)],
                    )
                )
                canvas.drawRoundRect(cb.to_skia(), 7.0, 7.0, cb_p)
                draw_text(canvas, "10°C", x=art.x, y=field_r.bottom + 6.0, size=30.0, color=th.text_muted, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)
                draw_text(canvas, "35°C", x=cb.right + 12.0, y=field_r.bottom + 6.0, size=30.0, color=th.coral, alpha=pr, theme=th, group=f"s03_t{idx}", check_overlap=False)

            if is_hi:
                draw_focus_ring(canvas, cell, color=th.sky, t=t, padding=4.0, radius=14.0, stroke_w=2.4, alpha=0.95, theme=th)

    scene.on_draw(render)
    return scene

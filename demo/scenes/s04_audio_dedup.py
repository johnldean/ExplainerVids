"""S04: Minimalist layout and voice checks with zero jargon and minimal words."""

from __future__ import annotations

import math

import skia

from explainervids.core.easing import ease_in_out_cubic, ease_out_cubic
from explainervids.core.layout import BBoxCollector, Rect, SAFE_RECT
from explainervids.core.scene import Scene, SceneContext
from explainervids.primitives.shapes import draw_badge, draw_bg, draw_card
from explainervids.primitives.text import draw_text, draw_title
from explainervids.theme import parse_hex

SCENE_ID = "S04"


def build_scene(ctx: SceneContext) -> Scene:
    scene = Scene(ctx, continuous=True)

    def render(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        th = ctx.theme
        draw_bg(canvas, theme=th, style="radial", grid=False, vignette=True)

        p_hdr = ctx.progress(t, "s04.1", dur=0.55)
        draw_title(
            canvas,
            "Automatic checks",
            y=108.0,
            progress=p_hdr,
            alpha=p_hdr,
            theme=th,
            bboxes=bboxes,
            group="s04_hdr",
        )

        body = Rect(SAFE_RECT.x, 224.0, SAFE_RECT.w, 696.0)
        left, right = body.split_h([1.06, 0.94], gap=52.0)

        p_intro = ctx.progress(t, "s04.1", dur=0.6, offset=0.1)
        p_fix_layout = ctx.progress(t, "s04.2", dur=1.2, offset=0.2, ease=ease_in_out_cubic)
        p_fix_voice = ctx.progress(t, "s04.2", dur=0.85, offset=2.0, ease=ease_out_cubic)

        # ================= LEFT: LAYOUT CHECK =================
        draw_card(
            canvas,
            left,
            title="Layout  ·  0.1s",
            accent=th.green if p_fix_layout > 0.85 else th.coral,
            accent_bar="top",
            title_size=33.0,
            alpha=p_intro,
            progress=p_intro,
            theme=th,
            bboxes=bboxes,
            label="s04_layout_panel",
            group="s04_left",
            check_overlap=False,
        )

        # True 16:9 mini frame stage
        stage_w = left.w - 52.0
        stage_h = stage_w * (9.0 / 16.0)
        stage = Rect(left.x + 26.0, left.y + 92.0, stage_w, stage_h)
        canvas.drawRoundRect(stage.to_skia(), 10.0, 10.0, skia.Paint(Color=parse_hex(th.bg, p_intro), AntiAlias=True))
        canvas.drawRoundRect(
            stage.to_skia(), 10.0, 10.0,
            skia.Paint(Color=parse_hex(th.border_hi, 0.85 * p_intro), Style=skia.Paint.kStroke_Style, StrokeWidth=1.4, AntiAlias=True),
        )

        safe_y = stage.bottom - 56.0
        dash_p = skia.Paint(
            Color=parse_hex(th.green if p_fix_layout > 0.7 else th.coral, 0.85 * p_intro),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=2.0,
            AntiAlias=True,
        )
        dash_p.setPathEffect(skia.DashPathEffect.Make([10.0, 8.0], 0.0))
        canvas.drawLine(stage.x + 12.0, safe_y, stage.right - 12.0, safe_y, dash_p)
        draw_text(
            canvas, "Controls",
            x=stage.x + 18.0, y=safe_y + 10.0, max_width=stage.w - 36.0,
            size=30.0, color=th.text_dim, align="right",
            alpha=p_intro, theme=th, bboxes=bboxes, label="s04_ctrl_lbl", group="s04_left", check_overlap=False,
        )

        box_a = Rect(stage.x + 36.0, stage.y + 42.0, 336.0, 210.0)
        bx = (stage.x + 264.0) + (408.0 - 264.0) * p_fix_layout
        by = (stage.y + 120.0) + (42.0 - 120.0) * p_fix_layout
        box_b = Rect(bx, by, 352.0, 210.0)

        for rbox, btitle, bcol in ((box_a, "Chart", th.sky), (box_b, "Note", th.amber)):
            canvas.drawRoundRect(rbox.to_skia(), 10.0, 10.0, skia.Paint(Color=parse_hex(th.surface, 0.94 * p_intro), AntiAlias=True))
            bd = th.green if p_fix_layout > 0.85 else bcol
            canvas.drawRoundRect(
                rbox.to_skia(), 10.0, 10.0,
                skia.Paint(Color=parse_hex(bd, 0.85 * p_intro), Style=skia.Paint.kStroke_Style, StrokeWidth=2.0, AntiAlias=True),
            )
            draw_text(
                canvas, btitle, rect=rbox, size=34.0, weight="semibold", color=th.text,
                align="center", valign="middle", alpha=p_intro, theme=th,
                bboxes=bboxes, label=f"s04_{btitle}", group="s04_left", check_overlap=False,
            )

        ix0, iy0 = max(box_a.x, box_b.x), max(box_a.y, box_b.y)
        ix1, iy1 = min(box_a.right, box_b.right), min(box_a.bottom, box_b.bottom)
        if ix1 > ix0 + 2.0 and iy1 > iy0 + 2.0:
            pulse_a = 0.45 + 0.35 * abs(math.sin(t * 5.0))
            ov = skia.Rect.MakeLTRB(ix0, iy0, ix1, iy1)
            canvas.drawRect(ov, skia.Paint(Color=parse_hex(th.red, pulse_a * p_intro), AntiAlias=True))
            canvas.drawRect(ov, skia.Paint(Color=parse_hex(th.red, p_intro), Style=skia.Paint.kStroke_Style, StrokeWidth=2.5, AntiAlias=True))

        if 0.02 < p_fix_layout < 0.98:
            scan_y = stage.y + stage.h * p_fix_layout
            beam = skia.Paint(AntiAlias=True)
            beam.setShader(
                skia.GradientShader.MakeLinear(
                    points=[(stage.x, scan_y - 34.0), (stage.x, scan_y + 4.0)],
                    colors=[parse_hex(th.sky, 0.0), parse_hex(th.sky, 0.45)],
                )
            )
            canvas.drawRect(skia.Rect.MakeXYWH(stage.x + 2.0, max(stage.y, scan_y - 34.0), stage.w - 4.0, 36.0), beam)
            canvas.drawLine(stage.x + 2.0, scan_y, stage.right - 2.0, scan_y, skia.Paint(Color=parse_hex(th.sky, 1.0), StrokeWidth=3.0, AntiAlias=True))

        st_ok = p_fix_layout > 0.82
        draw_badge(
            canvas, "Pass  ·  0 overlaps" if st_ok else "Overlap found",
            x=left.x + 26.0, y=stage.bottom + 36.0,
            status="safe" if st_ok else "danger", dot=True, size=31.0,
            alpha=p_intro, theme=th, bboxes=bboxes, label="s04_b1", group="s04_left", check_overlap=False,
        )

        # ================= RIGHT: VOICE CHECK =================
        draw_card(
            canvas,
            right,
            title="Voice check",
            accent=th.green if p_fix_voice > 0.6 else th.amber,
            accent_bar="top",
            title_size=33.0,
            alpha=p_intro,
            progress=p_intro,
            theme=th,
            bboxes=bboxes,
            label="s04_voice_panel",
            group="s04_right",
            check_overlap=False,
        )

        wf_rect = Rect(right.x + 26.0, right.y + 92.0, right.w - 52.0, 174.0)
        canvas.drawRoundRect(wf_rect.to_skia(), 10.0, 10.0, skia.Paint(Color=parse_hex(th.surface_code, p_intro), AntiAlias=True))
        wf_col = th.green if p_fix_voice > 0.5 else th.amber
        n_bars = int((wf_rect.w - 36.0) // 12)
        bar_p = skia.Paint(Color=parse_hex(wf_col, 0.9 * p_intro), AntiAlias=True)
        for i in range(n_bars):
            bx = wf_rect.x + 18.0 + i * 12.0
            env = math.sin((i / max(1, n_bars - 1)) * math.pi)
            amp = (0.18 + 0.82 * abs(math.sin(i * 0.42 + t * 5.2))) * env
            bh = max(6.0, (wf_rect.h - 28.0) * amp)
            canvas.drawRoundRect(skia.Rect.MakeXYWH(bx, wf_rect.cy - bh * 0.5, 7.0, bh), 3.5, 3.5, bar_p)

        heard_box = Rect(right.x + 26.0, wf_rect.bottom + 46.0, right.w - 52.0, 168.0)
        canvas.drawRoundRect(heard_box.to_skia(), 10.0, 10.0, skia.Paint(Color=parse_hex(th.surface_hi, p_intro), AntiAlias=True))

        # Show plain-English misread -> fixed comparison directly (zero developer jargon!)
        if p_fix_voice < 0.45:
            draw_text(
                canvas, 'Heard:  "A ... I ... agents"',
                rect=heard_box.inset(24.0, 16.0), size=34.0, weight="medium", color=th.danger_fg, valign="middle",
                alpha=p_intro, theme=th, bboxes=bboxes, label="s04_heard_bad", group="s04_right", check_overlap=False,
            )
            draw_badge(
                canvas, "Pause flagged",
                x=right.x + 26.0, y=heard_box.bottom + 42.0, status="danger", dot=True, size=31.0,
                alpha=p_intro, theme=th, bboxes=bboxes, label="s04_v_st", group="s04_right", check_overlap=False,
            )
        else:
            draw_text(
                canvas, 'Heard:  "AI agents"',
                rect=heard_box.inset(24.0, 16.0), size=34.0, weight="medium", color=th.safe_fg, valign="middle",
                alpha=p_intro, theme=th, bboxes=bboxes, label="s04_heard_good", group="s04_right", check_overlap=False,
            )
            draw_badge(
                canvas, "Verified",
                x=right.x + 26.0, y=heard_box.bottom + 42.0, status="safe", dot=True, size=31.0,
                alpha=p_fix_voice, theme=th, bboxes=bboxes, label="s04_v_ok", group="s04_right", check_overlap=False,
            )

    scene.on_draw(render)
    return scene

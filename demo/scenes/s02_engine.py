"""S02: Minimalist 5-step pipeline with 16:9 sprocketed filmstrip and zero jargon."""

from __future__ import annotations

import math

import skia

from explainervids.core.easing import clamp, ease_out_cubic
from explainervids.core.layout import BBoxCollector, Rect, SAFE_RECT
from explainervids.core.scene import Scene, SceneContext
from explainervids.primitives.diagrams import draw_arrow
from explainervids.primitives.shapes import draw_bg, draw_card
from explainervids.primitives.text import draw_text, draw_title
from explainervids.theme import parse_hex

SCENE_ID = "S02"


def build_scene(ctx: SceneContext) -> Scene:
    scene = Scene(ctx, continuous=True)

    def render(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        th = ctx.theme
        draw_bg(canvas, theme=th, style="radial", grid=False, vignette=True)

        p_hdr = ctx.progress(t, "s02.1", dur=0.55)
        draw_title(
            canvas,
            "One script to video",
            y=108.0,
            progress=p_hdr,
            alpha=p_hdr,
            theme=th,
            bboxes=bboxes,
            group="s02_hdr",
        )

        top_row = Rect(SAFE_RECT.x, 224.0, SAFE_RECT.w, 336.0)
        st_script, st_voice, st_stage = top_row.split_h([0.92, 1.00, 1.18], gap=68.0)

        p_s1 = ctx.progress(t, "s02.1", dur=0.6, offset=0.08)
        p_s2 = ctx.progress(t, "s02.2", dur=0.65)
        p_s3 = ctx.progress(t, "s02.2", dur=0.7, offset=0.9)
        p_bot = ctx.progress(t, "s02.3", dur=0.7)

        cycle = (t * 0.45) % 3.0
        active_line = int(cycle)

        # 1. Script
        draw_card(
            canvas, st_script, title="1. Script", accent=th.sky, accent_bar="top",
            title_size=32.0, alpha=p_s1, progress=p_s1, theme=th,
            bboxes=bboxes, label="s02_script_card", group="s02_st1", check_overlap=False,
        )
        lines = ["Heading", "Grow bars", "Hold 0.5s"]
        for i, ltxt in enumerate(lines):
            ly = st_script.y + 92.0 + i * 68.0
            lr = Rect(st_script.x + 22.0, ly, st_script.w - 44.0, 50.0)
            is_act = i == active_line
            if is_act:
                canvas.drawRoundRect(
                    lr.to_skia(), 8.0, 8.0,
                    skia.Paint(Color=parse_hex(th.info_bg, 0.95 * p_s1), AntiAlias=True),
                )
            draw_text(
                canvas, ltxt, rect=Rect(lr.x + 14.0, lr.y, lr.w - 28.0, lr.h),
                size=31.0, weight="medium" if is_act else "regular",
                color=th.info_fg if is_act else th.text_muted,
                valign="middle", alpha=p_s1, theme=th, bboxes=bboxes,
                label=f"s02_sl_{i}", group="s02_st1", check_overlap=False,
            )

        # 2. Voice
        draw_card(
            canvas, st_voice, title="2. Voice", accent=th.amber, accent_bar="top",
            title_size=32.0, alpha=p_s2, progress=p_s2, theme=th,
            bboxes=bboxes, label="s02_voice_card", group="s02_st2", check_overlap=False,
        )
        wf_area = Rect(st_voice.x + 22.0, st_voice.y + 90.0, st_voice.w - 44.0, 162.0)
        wf_lanes = wf_area.split_v([1, 1, 1], gap=12.0)
        for li, lrect in enumerate(wf_lanes):
            canvas.drawRoundRect(
                lrect.to_skia(), 6.0, 6.0,
                skia.Paint(Color=parse_hex(th.surface_code, p_s2), AntiAlias=True),
            )
            n_b = int((lrect.w - 20.0) // 10)
            col = th.sky if li == active_line else th.amber
            bp = skia.Paint(Color=parse_hex(col, (0.95 if li == active_line else 0.55) * p_s2), AntiAlias=True)
            for b in range(n_b):
                bx = lrect.x + 10.0 + b * 10.0
                amp = 0.2 + 0.8 * abs(math.sin((b + li * 4.0) * 0.45 + t * 5.0))
                bh = max(4.0, (lrect.h - 10.0) * amp)
                canvas.drawRoundRect(skia.Rect.MakeXYWH(bx, lrect.cy - bh * 0.5, 5.5, bh), 2.5, 2.5, bp)

        draw_text(
            canvas, "Auto-timed",
            rect=Rect(st_voice.x, st_voice.bottom - 62.0, st_voice.w, 44.0),
            size=30.0, color=th.amber, align="center", valign="middle",
            alpha=p_s2, theme=th, bboxes=bboxes, label="s02_v_lbl", group="s02_st2", check_overlap=False,
        )

        # 3. Draw (16:9 miniature frame constructing a 2-bar Browser vs Direct chart in sync)
        draw_card(
            canvas, st_stage, title="3. Draw", accent=th.sky, accent_bar="top",
            title_size=32.0, alpha=p_s3, progress=p_s3, theme=th,
            bboxes=bboxes, label="s02_stage_card", group="s02_st3", check_overlap=False,
        )
        mini = Rect(st_stage.x + 22.0, st_stage.y + 84.0, st_stage.w - 44.0, st_stage.h - 106.0)
        if p_s3 > 0.02:
            canvas.drawRoundRect(mini.to_skia(), 10.0, 10.0, skia.Paint(Color=parse_hex(th.bg, p_s3), AntiAlias=True))
            canvas.drawRoundRect(
                mini.to_skia(), 10.0, 10.0,
                skia.Paint(Color=parse_hex(th.border_hi, 0.9 * p_s3), Style=skia.Paint.kStroke_Style, StrokeWidth=1.2, AntiAlias=True),
            )
            b0 = ease_out_cubic(clamp(cycle / 0.6))
            b1 = ease_out_cubic(clamp((cycle - 0.85) / 0.85))
            b2 = ease_out_cubic(clamp((cycle - 1.9) / 0.5))

            canvas.drawRect(
                skia.Rect.MakeXYWH(mini.x + 16.0, mini.y + 14.0, (mini.w - 32.0) * (cycle / 3.0), 3.0),
                skia.Paint(Color=parse_hex(th.sky, p_s3), AntiAlias=True),
            )
            draw_text(
                canvas, "Frame Speed",
                x=mini.x + 20.0, y=mini.y + 30.0, max_width=mini.w - 40.0,
                size=30.0, weight="semibold", color=th.text,
                alpha=b0 * p_s3, theme=th, bboxes=bboxes, label="s02_mini_t", group="s02_st3", check_overlap=False,
            )

            bar_specs = [("Browser", 0.22, th.coral), ("Direct", 0.92, th.green)]
            max_bw = mini.w - 196.0
            for bi, (blbl, bfrac, bcol) in enumerate(bar_specs):
                by = mini.y + 92.0 + bi * 58.0
                bw = max(8.0, max_bw * bfrac * b1)
                is_win = (bi == 1) and (b2 > 0.1)
                draw_text(
                    canvas, blbl, rect=Rect(mini.x + 20.0, by, 134.0, 34.0),
                    size=30.0, color=th.text if is_win else th.text_muted, valign="middle",
                    alpha=b1 * p_s3, theme=th, bboxes=bboxes, label=f"s02_mb_{bi}", group="s02_st3", check_overlap=False,
                )
                bar_r = skia.Rect.MakeXYWH(mini.x + 160.0, by + 3.0, bw, 28.0)
                canvas.drawRoundRect(
                    bar_r, 6.0, 6.0,
                    skia.Paint(Color=parse_hex(bcol, (1.0 if is_win else 0.75) * b1 * p_s3), AntiAlias=True),
                )
                if is_win:
                    canvas.drawRoundRect(
                        skia.Rect.MakeXYWH(mini.x + 156.0, by - 1.0, bw + 8.0, 36.0), 8.0, 8.0,
                        skia.Paint(Color=parse_hex(th.green, b2 * p_s3), Style=skia.Paint.kStroke_Style, StrokeWidth=2.0, AntiAlias=True),
                    )

        # Clean arrows without decorative glowing dots
        draw_arrow(canvas, st_script, st_voice, color=th.sky, glow=False, progress=p_s2, alpha=p_s2, theme=th, group="s02_flow")
        draw_arrow(canvas, st_voice, st_stage, color=th.sky, glow=False, progress=p_s3, alpha=p_s3, theme=th, group="s02_flow")

        # ================= BOTTOM ROW: 16:9 SPROCKETED FILMSTRIP -> JOIN =================
        bot_row = Rect(SAFE_RECT.x, 606.0, SAFE_RECT.w, 316.0)
        strip_card, snap_card = bot_row.split_h([1.62, 0.58], gap=68.0)

        draw_arrow(
            canvas,
            (st_stage.cx, st_stage.bottom + 6.0),
            (strip_card.right - 140.0, strip_card.y - 6.0),
            color=th.sky, style="elbow", glow=False, progress=p_bot, alpha=p_bot, theme=th, group="s02_flow",
        )

        draw_card(
            canvas, strip_card, title="4. Reuse still frames", accent=th.sky_muted, accent_bar="top",
            title_size=32.0, alpha=p_bot, progress=p_bot, theme=th,
            bboxes=bboxes, label="s02_strip_card", group="s02_bot1", check_overlap=False,
        )

        # True 16:9 sprocketed filmstrip (7 landscape frames)
        strip = Rect(strip_card.x + 24.0, strip_card.y + 84.0, strip_card.w - 48.0, 146.0)
        canvas.drawRoundRect(strip.to_skia(), 10.0, 10.0, skia.Paint(Color=parse_hex(th.bg, p_bot), AntiAlias=True))
        canvas.drawRoundRect(
            strip.to_skia(), 10.0, 10.0,
            skia.Paint(Color=parse_hex(th.border_hi, 0.8 * p_bot), Style=skia.Paint.kStroke_Style, StrokeWidth=1.2, AntiAlias=True),
        )
        # Sprocket holes along top and bottom rails
        sp_p = skia.Paint(Color=parse_hex(th.surface_hi, p_bot), AntiAlias=True)
        sx = strip.x + 14.0
        while sx < strip.right - 22.0:
            canvas.drawRoundRect(skia.Rect.MakeXYWH(sx, strip.y + 7.0, 14.0, 9.0), 2.5, 2.5, sp_p)
            canvas.drawRoundRect(skia.Rect.MakeXYWH(sx, strip.bottom - 16.0, 14.0, 9.0), 2.5, 2.5, sp_p)
            sx += 34.0

        n_frames = 7
        fgap = 10.0
        inner_w = strip.w - 28.0
        fw = (inner_w - fgap * (n_frames - 1)) / n_frames
        fh = min(strip.h - 46.0, fw * (9.0 / 16.0))
        fy = strip.cy - fh * 0.5
        active_set = {0, 1, 4, 6}
        scan_idx = int(t * 3.5) % n_frames
        for i in range(n_frames):
            fx = strip.x + 14.0 + i * (fw + fgap)
            is_act = i in active_set
            is_cur = i == scan_idx
            fr = skia.Rect.MakeXYWH(fx, fy, fw, fh)
            fill_c = th.sky_deep if is_act else th.surface_code
            bd_c = th.sky if (is_act or is_cur) else th.border
            canvas.drawRoundRect(fr, 6.0, 6.0, skia.Paint(Color=parse_hex(fill_c, p_bot), AntiAlias=True))
            canvas.drawRoundRect(
                fr, 6.0, 6.0,
                skia.Paint(Color=parse_hex(bd_c, (1.0 if is_cur else 0.75) * p_bot), Style=skia.Paint.kStroke_Style, StrokeWidth=2.2 if is_cur else 1.2, AntiAlias=True),
            )
            if is_act:
                tri = skia.Path()
                tri.moveTo(fx + fw * 0.5 - 6.0, fy + fh * 0.5 - 9.0)
                tri.lineTo(fx + fw * 0.5 + 10.0, fy + fh * 0.5)
                tri.lineTo(fx + fw * 0.5 - 6.0, fy + fh * 0.5 + 9.0)
                tri.close()
                canvas.drawPath(tri, skia.Paint(Color=parse_hex(th.sky, 0.95 * p_bot), AntiAlias=True))
            else:
                bar_p = skia.Paint(Color=parse_hex(th.text_dim, 0.75 * p_bot), AntiAlias=True)
                canvas.drawRoundRect(skia.Rect.MakeXYWH(fx + fw * 0.5 - 7.5, fy + fh * 0.5 - 9.0, 5.0, 18.0), 2.0, 2.0, bar_p)
                canvas.drawRoundRect(skia.Rect.MakeXYWH(fx + fw * 0.5 + 2.5, fy + fh * 0.5 - 9.0, 5.0, 18.0), 2.0, 2.0, bar_p)

        draw_text(
            canvas, "Blue = draw   ·   Dark = reuse",
            x=strip_card.x + 24.0, y=strip.bottom + 24.0, max_width=strip_card.w - 48.0,
            size=30.0, color=th.text_muted, alpha=p_bot, theme=th,
            bboxes=bboxes, label="s02_strip_key", group="s02_bot1", check_overlap=False,
        )

        draw_arrow(canvas, strip_card, snap_card, color=th.green, glow=False, progress=p_bot, alpha=p_bot, theme=th, group="s02_flow")
        draw_card(
            canvas, snap_card, title="5. Join", accent=th.green, accent_bar="top",
            title_size=32.0, alpha=p_bot, progress=p_bot, theme=th,
            bboxes=bboxes, label="s02_snap_card", group="s02_bot2", check_overlap=False,
        )
        draw_text(
            canvas, "~1 sec",
            rect=Rect(snap_card.x + 20.0, snap_card.y + 102.0, snap_card.w - 40.0, 88.0),
            size=60.0, weight="bold", color=th.green, align="center", valign="middle",
            alpha=p_bot, theme=th, bboxes=bboxes, label="s02_snap_big", group="s02_bot2", check_overlap=False,
        )
        draw_text(
            canvas, "Snap scenes",
            rect=Rect(snap_card.x + 20.0, snap_card.y + 206.0, snap_card.w - 40.0, 48.0),
            size=30.0, color=th.text_muted, align="center", valign="middle",
            alpha=p_bot, theme=th, bboxes=bboxes, label="s02_snap_sub", group="s02_bot2", check_overlap=False,
        )

    scene.on_draw(render)
    return scene

"""S05: Minimalist two-speed breakdown with 16:9 scene clips and zero clutter."""

from __future__ import annotations

import skia

from explainervids.core.layout import BBoxCollector, Rect, SAFE_RECT
from explainervids.core.scene import Scene, SceneContext
from explainervids.primitives.diagrams import draw_arrow, draw_node
from explainervids.primitives.shapes import draw_bg, draw_card
from explainervids.primitives.text import draw_text, draw_title
from explainervids.theme import parse_hex

SCENE_ID = "S05"


def build_scene(ctx: SceneContext) -> Scene:
    scene = Scene(ctx, continuous=True)

    def render(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        th = ctx.theme
        draw_bg(canvas, theme=th, style="radial", grid=False, vignette=True)

        p_hdr = ctx.progress(t, "s05.1", dur=0.55)
        draw_title(
            canvas,
            "Fast default. Polish on request.",
            y=108.0,
            progress=p_hdr,
            alpha=p_hdr,
            theme=th,
            bboxes=bboxes,
            group="s05_hdr",
        )

        cols = Rect(SAFE_RECT.x, 232.0, SAFE_RECT.w, 578.0)
        left, right = cols.split_h([1.0, 1.0], gap=48.0)

        p_fast = ctx.progress(t, "s05.1", dur=0.75, offset=0.1)
        p_pol = ctx.progress(t, "s05.2", dur=0.75)

        # ================= LEFT: 80/20 FAST DEFAULT =================
        draw_card(
            canvas, left, title="80/20 Fast  ·  ~2 min",
            accent=th.sky, accent_bar="top", title_size=34.0,
            alpha=p_fast, progress=p_fast, theme=th,
            bboxes=bboxes, label="s05_fast_card", group="s05_left", check_overlap=False,
        )

        diag = Rect(left.x + 28.0, left.y + 132.0, left.w - 56.0, 344.0)
        n_script = Rect(diag.x, diag.cy - 48.0, 174.0, 96.0)
        n_video = Rect(diag.right - 174.0, diag.cy - 48.0, 174.0, 96.0)
        mid_x = diag.x + 250.0
        mid_w = diag.w - 500.0
        agent_slots = Rect(mid_x, diag.y, mid_w, diag.h).split_v([1, 1, 1], gap=24.0)

        draw_node(
            canvas, n_script, title="Script", accent=th.sky,
            title_size=32.0, alpha=p_fast, progress=p_fast, theme=th,
            bboxes=bboxes, label="s05_n_scr", group="s05_left",
        )
        draw_node(
            canvas, n_video, title="Video", accent=th.green,
            title_size=32.0, alpha=p_fast, progress=p_fast, theme=th,
            bboxes=bboxes, label="s05_n_vid", group="s05_left",
        )

        for idx, (ar, (atitle, acol)) in enumerate(zip(agent_slots, (("Agent 1", th.sky), ("Agent 2", th.amber), ("Agent 3", th.green)))):
            draw_node(
                canvas, ar, title=atitle, accent=acol,
                title_size=31.0, alpha=p_fast, progress=p_fast, theme=th,
                bboxes=bboxes, label=f"s05_ag_{idx}", group="s05_left",
            )
            draw_arrow(
                canvas, (n_script.right + 4.0, n_script.cy), (ar.x - 4.0, ar.cy), color=acol, style="curved",
                curve=0.14 if idx == 0 else (-0.14 if idx == 2 else 0.0), glow=False,
                alpha=p_fast, progress=p_fast, theme=th, group="s05_left",
            )
            draw_arrow(
                canvas, (ar.right + 4.0, ar.cy), (n_video.x - 4.0, n_video.cy), color=acol, style="curved",
                curve=-0.14 if idx == 0 else (0.14 if idx == 2 else 0.0), glow=False,
                alpha=p_fast, progress=p_fast, theme=th, group="s05_left",
            )

        # ================= RIGHT: DEEP POLISH (16:9 CLIPS ON TIMELINE RAIL) =================
        draw_card(
            canvas, right, title="Polish  ·  ~4 sec / scene",
            accent=th.green, accent_bar="top", title_size=34.0,
            alpha=p_pol, progress=p_pol, theme=th,
            bboxes=bboxes, label="s05_pol_card", group="s05_right", check_overlap=False,
        )

        # Horizontal timeline rail
        rail_y = right.y + 392.0
        canvas.drawLine(
            right.x + 28.0, rail_y, right.right - 28.0, rail_y,
            skia.Paint(Color=parse_hex(th.border_hi, 0.85 * p_pol), StrokeWidth=2.0, AntiAlias=True),
        )

        # Five recognizable 16:9 video clips along the rail; only S3 lifts to edit!
        n_clips = 5
        cgap = 14.0
        usable_w = right.w - 56.0
        cw = (usable_w - cgap * (n_clips - 1)) / n_clips
        ch = cw * (9.0 / 16.0) + 28.0  # 16:9 frame + clean label room
        base_y = rail_y - ch - 24.0
        lift = 74.0 * (0.5 + 0.5 * (1.0 - abs(((t * 0.55) % 2.0) - 1.0))) * p_pol

        for si in range(n_clips):
            cx = right.x + 28.0 + si * (cw + cgap)
            is_edit = si == 2
            dr = Rect(cx, base_y - (lift if is_edit else 0.0), cw, ch)
            canvas.drawRoundRect(
                dr.to_skia(), 8.0, 8.0,
                skia.Paint(Color=parse_hex(th.info_bg if is_edit else th.surface_code, p_pol), AntiAlias=True),
            )
            canvas.drawRoundRect(
                dr.to_skia(), 8.0, 8.0,
                skia.Paint(
                    Color=parse_hex(th.sky if is_edit else th.border, p_pol),
                    Style=skia.Paint.kStroke_Style,
                    StrokeWidth=2.4 if is_edit else 1.2,
                    AntiAlias=True,
                ),
            )
            # Tiny top timeline bar inside each 16:9 clip
            canvas.drawRect(
                skia.Rect.MakeXYWH(dr.x + 8.0, dr.y + 8.0, dr.w - 16.0, 3.0),
                skia.Paint(Color=parse_hex(th.sky if is_edit else th.border_hi, p_pol), AntiAlias=True),
            )
            draw_text(
                canvas, f"S{si + 1}", rect=Rect(dr.x, dr.y + 18.0, dr.w, 38.0),
                size=31.0, weight="bold", color=th.sky if is_edit else th.text_muted, align="center", valign="middle",
                alpha=p_pol, theme=th, bboxes=bboxes, label=f"s05_sc_{si}", group="s05_right", check_overlap=False,
            )
            draw_text(
                canvas, "Edit" if is_edit else "Saved", rect=Rect(dr.x, dr.y + 56.0, dr.w, 34.0),
                size=30.0, color=th.green if is_edit else th.text_dim, align="center", valign="middle",
                alpha=p_pol, theme=th, bboxes=bboxes, label=f"s05_st_{si}", group="s05_right", check_overlap=False,
            )

        # Quiet closing line (no giant box, no redundant badge)
        p_close = ctx.progress(t, "s05.2", dur=0.6, offset=1.2)
        draw_text(
            canvas,
            "Built by ExplainerVids.",
            x=SAFE_RECT.x, y=854.0, max_width=SAFE_RECT.w,
            size=34.0, weight="medium", color=th.text_muted, align="center",
            alpha=p_close, theme=th, bboxes=bboxes, label="s05_close", group="s05_foot",
        )

    scene.on_draw(render)
    return scene

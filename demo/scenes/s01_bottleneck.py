"""S01: Minimalist 80/20 thesis + browser camera detour vs direct 16:9 filmstrip."""

from __future__ import annotations

import math

import skia

from explainervids.core.easing import ease_out_cubic
from explainervids.core.layout import BBoxCollector, Rect, SAFE_RECT
from explainervids.core.scene import Scene, SceneContext
from explainervids.primitives.diagrams import draw_arrow
from explainervids.primitives.shapes import draw_bg, draw_counter
from explainervids.primitives.text import draw_text, draw_title
from explainervids.theme import parse_hex

SCENE_ID = "S01"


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

    # Fuselage (nose at +50, tail cone at -50, thickness ~13)
    body = skia.Path()
    body.moveTo(-48 * s, -2.5 * s)
    body.lineTo(30 * s, -6.5 * s)
    body.quadTo(48 * s, -6.5 * s, 52 * s, 0.0)
    body.quadTo(48 * s, 6.5 * s, 28 * s, 6.5 * s)
    body.lineTo(-44 * s, 3.8 * s)
    body.lineTo(-50 * s, -0.5 * s)
    body.close()

    # Vertical tail fin (realistic height ~18% of length)
    tail = skia.Path()
    tail.moveTo(-46 * s, -2.0 * s)
    tail.lineTo(-33 * s, -2.0 * s)
    tail.lineTo(-43 * s, -18.5 * s)
    tail.lineTo(-49 * s, -18.5 * s)
    tail.close()

    # Horizontal tail stabilizer
    hstab = skia.Path()
    hstab.moveTo(-46 * s, 0.5 * s)
    hstab.lineTo(-34 * s, 0.5 * s)
    hstab.lineTo(-39 * s, 4.5 * s)
    hstab.lineTo(-48 * s, 4.5 * s)
    hstab.close()

    # Swept main wing (mid-low fuselage)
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

    # Cockpit windshield cutout
    glass = skia.Path()
    glass.moveTo(33 * s, -4.8 * s)
    glass.lineTo(43 * s, -3.5 * s)
    glass.lineTo(40 * s, -0.8 * s)
    glass.lineTo(32 * s, -1.2 * s)
    glass.close()
    canvas.drawPath(glass, skia.Paint(Color=parse_hex("#141414", 0.85 * alpha), AntiAlias=True))
    canvas.restore()


def _draw_flipbook_frame_plane(
    canvas: skia.Canvas,
    rect: Rect,
    step_u: float,
    plane_col: str,
    accent: str,
    alpha: float,
    th,
) -> None:
    """Show a recognizable airplane climbing smoothly across a dotted trajectory."""
    u = step_u % 1.0
    hy = rect.bottom - rect.h * 0.20
    canvas.drawLine(
        rect.x + 12.0, hy, rect.right - 12.0, hy,
        skia.Paint(Color=parse_hex(th.border_hi, 0.55 * alpha), StrokeWidth=1.0, AntiAlias=True),
    )
    x0, y0 = rect.x + rect.w * 0.16, hy - 6.0
    x1, y1 = rect.right - rect.w * 0.16, rect.y + rect.h * 0.28
    cx_ctrl, cy_ctrl = (x0 + x1) * 0.52, y0 - rect.h * 0.10
    arc = skia.Path()
    arc.moveTo(x0, y0)
    arc.quadTo(cx_ctrl, cy_ctrl, x1, y1)
    dp = skia.Paint(Color=parse_hex(accent, 0.45 * alpha), Style=skia.Paint.kStroke_Style, StrokeWidth=1.5, AntiAlias=True)
    dp.setPathEffect(skia.DashPathEffect.Make([4.0, 4.0], 0.0))
    canvas.drawPath(arc, dp)

    om = 1.0 - u
    px = om * om * x0 + 2 * om * u * cx_ctrl + u * u * x1
    py = om * om * y0 + 2 * om * u * cy_ctrl + u * u * y1
    dx = 2 * om * (cx_ctrl - x0) + 2 * u * (x1 - cx_ctrl)
    dy = 2 * om * (cy_ctrl - y0) + 2 * u * (y1 - cy_ctrl)
    pitch = -math.degrees(math.atan2(dy, dx))
    _draw_airplane_side(canvas, px, py, length=min(rect.w * 0.36, 72.0), pitch_deg=pitch, color=plane_col, accent=accent, alpha=alpha)


def _draw_camera_icon(canvas: skia.Canvas, rect: Rect, flash: float, col: str, alpha: float, th) -> None:
    """Draw a recognizable proportioned camera body with viewfinder hump and glass lens."""
    cx, cy = rect.cx, rect.cy - 6.0
    bw, bh = 104.0, 68.0
    hump = skia.Path()
    hump.moveTo(cx - 22.0, cy - bh * 0.5 + 2.0)
    hump.lineTo(cx - 14.0, cy - bh * 0.5 - 14.0)
    hump.lineTo(cx + 14.0, cy - bh * 0.5 - 14.0)
    hump.lineTo(cx + 22.0, cy - bh * 0.5 + 2.0)
    hump.close()
    canvas.drawPath(hump, skia.Paint(Color=parse_hex(th.surface_hi, alpha), AntiAlias=True))
    canvas.drawPath(hump, skia.Paint(Color=parse_hex(col, 0.85 * alpha), Style=skia.Paint.kStroke_Style, StrokeWidth=1.8, AntiAlias=True))

    canvas.drawRoundRect(
        skia.Rect.MakeXYWH(cx + 28.0, cy - bh * 0.5 - 7.0, 14.0, 7.0), 2.5, 2.5,
        skia.Paint(Color=parse_hex(col, 0.9 * alpha), AntiAlias=True),
    )

    body_r = skia.Rect.MakeXYWH(cx - bw * 0.5, cy - bh * 0.5, bw, bh)
    canvas.drawRoundRect(body_r, 10.0, 10.0, skia.Paint(Color=parse_hex(th.surface_hi, alpha), AntiAlias=True))
    canvas.drawRoundRect(
        body_r, 10.0, 10.0,
        skia.Paint(Color=parse_hex(col, 0.9 * alpha), Style=skia.Paint.kStroke_Style, StrokeWidth=2.0, AntiAlias=True),
    )
    canvas.drawCircle(cx, cy + 2.0, 22.0, skia.Paint(Color=parse_hex(th.bg, alpha), AntiAlias=True))
    canvas.drawCircle(
        cx, cy + 2.0, 22.0,
        skia.Paint(Color=parse_hex(col, 0.95 * alpha), Style=skia.Paint.kStroke_Style, StrokeWidth=2.2, AntiAlias=True),
    )
    canvas.drawCircle(cx, cy + 2.0, 12.0, skia.Paint(Color=parse_hex(th.sky_deep, alpha), AntiAlias=True))
    canvas.drawCircle(cx - 4.0, cy - 2.0, 3.5, skia.Paint(Color=parse_hex(th.text, 0.8 * alpha), AntiAlias=True))

    if flash > 0.05:
        fl = skia.Paint(Color=parse_hex(th.amber, flash * alpha), AntiAlias=True)
        fl.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 6.0))
        canvas.drawCircle(cx + 34.0, cy - 18.0, 8.0 * flash + 2.5, fl)


def build_scene(ctx: SceneContext) -> Scene:
    scene = Scene(ctx, continuous=True)

    def render(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        th = ctx.theme
        draw_bg(canvas, theme=th, style="radial", grid=False, vignette=True)

        p_hdr = ctx.progress(t, "s01.1", dur=0.55)
        draw_title(
            canvas,
            "Fast first. Polish on request.",
            y=108.0,
            progress=p_hdr,
            alpha=p_hdr,
            theme=th,
            bboxes=bboxes,
            group="s01_hdr",
        )

        body = Rect(SAFE_RECT.x, 232.0, SAFE_RECT.w, 680.0)
        left, right = body.split_h([1.0, 1.0], gap=72.0)

        p_old = ctx.progress(t, "s01.2", dur=0.75)
        p_new = ctx.progress(t, "s01.3", dur=0.75)

        div_x = (left.right + right.x) * 0.5
        canvas.drawLine(
            div_x, body.y + 8.0, div_x, body.bottom - 20.0,
            skia.Paint(Color=parse_hex(th.border, 0.85 * p_old), StrokeWidth=1.2, AntiAlias=True),
        )

        # ================= LEFT: BROWSER DETOUR =================
        draw_text(
            canvas, "Browser",
            x=left.x, y=left.y, max_width=left.w,
            size=34.0, weight="semibold", color=th.coral,
            alpha=p_old, theme=th, bboxes=bboxes, label="s01_old_lbl", group="s01_left",
        )

        browser = Rect(left.x, left.y + 66.0, 354.0, 232.0)
        canvas.drawRoundRect(browser.to_skia(), 12.0, 12.0, skia.Paint(Color=parse_hex(th.surface, p_old), AntiAlias=True))
        canvas.drawRoundRect(
            browser.to_skia(), 12.0, 12.0,
            skia.Paint(Color=parse_hex(th.border_hi, p_old), Style=skia.Paint.kStroke_Style, StrokeWidth=1.4, AntiAlias=True),
        )
        for di, dcol in enumerate((th.red, th.amber, th.green)):
            canvas.drawCircle(browser.x + 22.0 + di * 16.0, browser.y + 18.0, 4.5, skia.Paint(Color=parse_hex(dcol, 0.75 * p_old), AntiAlias=True))
        canvas.drawLine(browser.x, browser.y + 34.0, browser.right, browser.y + 34.0, skia.Paint(Color=parse_hex(th.border, p_old), StrokeWidth=1.0))

        art_box = Rect(browser.x + 12.0, browser.y + 42.0, browser.w - 24.0, browser.h - 52.0)
        canvas.drawRoundRect(art_box.to_skia(), 6.0, 6.0, skia.Paint(Color=parse_hex(th.bg, p_old), AntiAlias=True))
        _draw_flipbook_frame_plane(canvas, art_box, t * 0.28, th.text, th.sky, p_old, th)

        flash = max(0.0, math.sin(t * 2.2) ** 14) * p_old
        if flash > 0.02:
            canvas.drawRoundRect(art_box.to_skia(), 6.0, 6.0, skia.Paint(Color=parse_hex(th.text, 0.14 * flash), AntiAlias=True))

        cam_area = Rect(browser.right + 66.0, left.y + 74.0, 156.0, 214.0)
        copy_box = Rect(cam_area.right + 66.0, left.y + 104.0, 174.0, 154.0)

        _draw_camera_icon(canvas, Rect(cam_area.x, cam_area.y + 16.0, cam_area.w, 130.0), flash, th.coral, p_old, th)
        draw_text(
            canvas, "Photo",
            rect=Rect(cam_area.x, cam_area.y + 150.0, cam_area.w, 46.0),
            size=30.0, weight="medium", color=th.coral, align="center", valign="middle",
            alpha=p_old, theme=th, bboxes=bboxes, label="s01_cam_lbl", group="s01_left", check_overlap=False,
        )

        canvas.drawRoundRect(copy_box.to_skia(), 12.0, 12.0, skia.Paint(Color=parse_hex(th.surface, p_old), AntiAlias=True))
        canvas.drawRoundRect(
            copy_box.to_skia(), 12.0, 12.0,
            skia.Paint(Color=parse_hex(th.red, 0.75 * p_old), Style=skia.Paint.kStroke_Style, StrokeWidth=1.5, AntiAlias=True),
        )
        draw_text(
            canvas, "Copy",
            rect=copy_box,
            size=32.0, weight="semibold", color=th.red, align="center", valign="middle",
            alpha=p_old, theme=th, bboxes=bboxes, label="s01_copy_t", group="s01_left", check_overlap=False,
        )

        draw_arrow(
            canvas, browser, (cam_area.x + 10.0, browser.cy), color=th.coral, progress=p_old,
            glow=False, alpha=p_old, theme=th, group="s01_left",
        )
        draw_arrow(
            canvas, (cam_area.right - 10.0, browser.cy), copy_box, color=th.red, progress=p_old,
            glow=False, alpha=p_old, theme=th, group="s01_left",
        )

        # Frame time ratio bar (strict percentage so numbers never conflict!)
        bar_y = left.y + 356.0
        bar_w = left.w - 8.0
        paint_w = bar_w * 0.05
        detour_w = bar_w * 0.95 * ease_out_cubic(p_old)
        canvas.drawRoundRect(skia.Rect.MakeXYWH(left.x, bar_y, bar_w, 32.0), 7.0, 7.0, skia.Paint(Color=parse_hex(th.surface, p_old), AntiAlias=True))
        canvas.drawRoundRect(skia.Rect.MakeXYWH(left.x, bar_y, paint_w, 32.0), 6.0, 6.0, skia.Paint(Color=parse_hex(th.sky, p_old), AntiAlias=True))
        if detour_w > 4.0:
            canvas.drawRoundRect(
                skia.Rect.MakeXYWH(left.x + paint_w + 4.0, bar_y, max(0.0, detour_w - 4.0), 32.0), 6.0, 6.0,
                skia.Paint(Color=parse_hex(th.red, 0.88 * p_old), AntiAlias=True),
            )
        draw_text(
            canvas, "5% draw  ·  95% detour",
            x=left.x, y=bar_y + 46.0, max_width=left.w, size=30.0, color=th.text_muted,
            alpha=p_old, theme=th, bboxes=bboxes, label="s01_old_bar_lbl", group="s01_left",
        )

        draw_counter(
            canvas, 15.0 * p_old,
            rect=Rect(left.x, left.y + 472.0, 420.0, 128.0),
            fmt="{:.0f}", suffix=" fps", caption="4 browser workers",
            color=th.red, size=66.0, caption_size=30.0, align="left",
            alpha=p_old, theme=th, bboxes=bboxes, label="s01_old_fps", group="s01_left",
        )

        # ================= RIGHT: DIRECT TO FILMSTRIP =================
        draw_text(
            canvas, "ExplainerVids",
            x=right.x, y=right.y, max_width=right.w,
            size=34.0, weight="semibold", color=th.sky,
            alpha=p_new, theme=th, bboxes=bboxes, label="s01_new_lbl", group="s01_right",
        )

        strip = Rect(right.x, right.y + 66.0, right.w, 232.0)
        if p_new > 0.01:
            canvas.save()
            canvas.clipRRect(skia.RRect.MakeRectXY(strip.to_skia(), 14.0, 14.0), doAntiAlias=True)
            canvas.drawRect(strip.to_skia(), skia.Paint(Color=parse_hex(th.surface, p_new), AntiAlias=True))

            sp_step = 40.0
            scroll = (t * 210.0) % sp_step
            sp_p = skia.Paint(Color=parse_hex(th.bg, p_new), AntiAlias=True)
            sx = strip.x - scroll
            while sx < strip.right + sp_step:
                canvas.drawRoundRect(skia.Rect.MakeXYWH(sx, strip.y + 10.0, 18.0, 12.0), 3.0, 3.0, sp_p)
                canvas.drawRoundRect(skia.Rect.MakeXYWH(sx, strip.bottom - 22.0, 18.0, 12.0), 3.0, 3.0, sp_p)
                sx += sp_step

            # True 16:9 flipbook frames (240 x 135)
            fh = strip.h - 68.0
            fw = fh * (16.0 / 9.0)
            fgap = 16.0
            fstep = fw + fgap
            fscroll = (t * 210.0) % fstep
            base_idx = int((t * 210.0) // fstep)
            fx = strip.x - fscroll - fstep
            i = 0
            while fx < strip.right + fstep:
                fr = Rect(fx, strip.y + 34.0, fw, fh)
                is_hero = abs(fr.cx - strip.cx) < fw * 0.55
                canvas.drawRoundRect(
                    fr.to_skia(), 8.0, 8.0,
                    skia.Paint(Color=parse_hex(th.surface_hi if is_hero else th.bg, p_new), AntiAlias=True),
                )
                canvas.drawRoundRect(
                    fr.to_skia(), 8.0, 8.0,
                    skia.Paint(
                        Color=parse_hex(th.sky if is_hero else th.border, (0.95 if is_hero else 0.7) * p_new),
                        Style=skia.Paint.kStroke_Style,
                        StrokeWidth=2.2 if is_hero else 1.2,
                        AntiAlias=True,
                    ),
                )
                frame_u = ((base_idx + i) * 0.22) % 1.0
                _draw_flipbook_frame_plane(canvas, fr, frame_u, th.text, th.sky, p_new, th)
                fx += fstep
                i += 1

            canvas.restore()
            canvas.drawRoundRect(
                strip.to_skia(), 14.0, 14.0,
                skia.Paint(Color=parse_hex(th.sky, 0.55 * p_new), Style=skia.Paint.kStroke_Style, StrokeWidth=1.5, AntiAlias=True),
            )

        canvas.drawRoundRect(skia.Rect.MakeXYWH(right.x, bar_y, bar_w, 32.0), 7.0, 7.0, skia.Paint(Color=parse_hex(th.surface, p_new), AntiAlias=True))
        direct_w = max(22.0, bar_w * (15.0 / 132.0) * ease_out_cubic(p_new))
        canvas.drawRoundRect(skia.Rect.MakeXYWH(right.x, bar_y, direct_w, 32.0), 6.0, 6.0, skia.Paint(Color=parse_hex(th.green, p_new), AntiAlias=True))
        draw_text(
            canvas, "Direct paint  ·  no detour",
            x=right.x, y=bar_y + 46.0, max_width=right.w, size=30.0, color=th.text_muted,
            alpha=p_new, theme=th, bboxes=bboxes, label="s01_new_bar_lbl", group="s01_right",
        )

        draw_counter(
            canvas, 132.0 * p_new,
            rect=Rect(right.x, right.y + 472.0, 480.0, 128.0),
            fmt="{:.0f}", suffix=" fps", caption="Nearly 9x faster",
            color=th.green, size=66.0, caption_size=30.0, align="left",
            alpha=p_new, theme=th, bboxes=bboxes, label="s01_new_fps", group="s01_right",
        )

    scene.on_draw(render)
    return scene

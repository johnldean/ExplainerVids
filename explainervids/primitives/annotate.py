"""Annotation primitives: images and SVG illustrations, backed labels, leader-line callouts, and source chips."""

from __future__ import annotations

import math
import os
from functools import lru_cache
from pathlib import Path

import skia

from explainervids.core.easing import clamp
from explainervids.core.layout import SAFE_RECT, BBoxCollector, Rect
from explainervids.core.deps import note_dependency
from explainervids.theme import DEFAULT_THEME, Theme, make_font, parse_hex

_SAMPLING = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)


@lru_cache(maxsize=64)
def _image(path: str, mtime_ns: int) -> skia.Image:
    img = skia.Image.open(path)
    if img is None:
        raise FileNotFoundError(f"Could not decode image: {path}")
    return img


def load_image(path: str | os.PathLike[str]) -> skia.Image:
    """Decode an image once per process (reloaded when the file changes); recorded as a scene input."""
    p = os.path.abspath(os.fspath(path))
    note_dependency(p)
    return _image(p, os.stat(p).st_mtime_ns)


def _fit(iw: float, ih: float, r: Rect, fit: str) -> skia.Rect:
    s = min(r.w / iw, r.h / ih) if fit == "contain" else max(r.w / iw, r.h / ih)
    w, h = iw * s, ih * s
    return skia.Rect.MakeXYWH(r.x + (r.w - w) / 2, r.y + (r.h - h) / 2, w, h)


def draw_image(
    canvas: skia.Canvas,
    path: str | os.PathLike[str],
    rect: Rect,
    fit: str = "contain",
    radius: float = 14.0,
    alpha: float = 1.0,
    bg: str | None = None,
) -> Rect:
    """Draw a photo or figure into `rect` ("contain" letterboxes, "cover" crops), with rounded corners.

    `bg` paints behind the image first (e.g. "#FFFFFF" for transparent handbook figures on a dark slide).
    """
    a = clamp(alpha)
    img = load_image(path)
    dst = _fit(img.width(), img.height(), rect, fit)
    if a <= 0.002:
        return Rect(dst.x(), dst.y(), dst.width(), dst.height())
    canvas.save()
    clip = rect.to_skia() if fit == "cover" else dst
    canvas.clipRRect(skia.RRect.MakeRectXY(clip, radius, radius), True)
    if bg:
        canvas.drawRect(dst, skia.Paint(Color=parse_hex(bg, a)))
    canvas.drawImageRect(img, dst, _SAMPLING, skia.Paint(Alphaf=a))
    canvas.restore()
    return Rect(dst.x(), dst.y(), dst.width(), dst.height())


@lru_cache(maxsize=32)
def _svg_bytes(path: str, mtime_ns: int) -> bytes:
    return Path(path).read_bytes()


def draw_svg(
    canvas: skia.Canvas,
    path: str | os.PathLike[str],
    rect: Rect,
    alpha: float = 1.0,
) -> Rect:
    """Draw a vector illustration (SVG file) crisply at any size, fit inside `rect` keeping its aspect.

    Real SVG artwork (an open-licensed diagram, or one drawn for the video) beats boxes and circles for
    physical objects: a tire, a balloon, an instrument, an aircraft outline.
    """
    p = os.path.abspath(os.fspath(path))
    note_dependency(p)
    dom = skia.SVGDOM.MakeFromStream(skia.MemoryStream(_svg_bytes(p, os.stat(p).st_mtime_ns)))
    if dom is None:
        raise ValueError(f"Could not parse SVG: {p}")
    size = dom.containerSize()
    w0, h0 = float(size.width()), float(size.height())
    if w0 <= 0 or h0 <= 0:
        w0, h0 = rect.w, rect.h
        dom.setContainerSize(skia.Size(w0, h0))
    dst = _fit(w0, h0, rect, "contain")
    a = clamp(alpha)
    if a > 0.002:
        canvas.save()
        if a < 0.999:
            canvas.saveLayerAlpha(dst, int(round(a * 255)))
        canvas.translate(dst.x(), dst.y())
        canvas.scale(dst.width() / w0, dst.height() / h0)
        dom.render(canvas)
        if a < 0.999:
            canvas.restore()
        canvas.restore()
    return Rect(dst.x(), dst.y(), dst.width(), dst.height())


def draw_label(
    canvas: skia.Canvas,
    text: str,
    x: float,
    y: float,
    size: float = 30.0,
    color: str | None = None,
    weight: str = "semibold",
    align: str = "left",
    backing: str | None = None,
    backing_alpha: float = 0.80,
    runs: list[tuple[str, str | None, str]] | None = None,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "label",
    check_overlap: bool = True,
) -> Rect:
    """One line of text on a rounded dark backing, so it reads over maps, photos, and plotted data.

    `y` is the top of the line box; `align` is relative to `x`. `runs` = [(text, color, weight), ...] draws
    differently coloured pieces on one backing (e.g. a name, then a value) in place of `text`.
    Returns the text rect (backing excluded).
    """
    a = clamp(alpha)
    parts = runs or [(text, color, weight)]
    fonts = [make_font(size, weight=wt) for _, _, wt in parts]
    widths = [float(f.measureText(t)) for f, (t, _, _) in zip(fonts, parts)]
    w = sum(widths)
    if align == "center":
        x -= w / 2
    elif align == "right":
        x -= w
    h = size * 1.22
    r = Rect(x, y, w, h)
    if a <= 0.002 or w <= 0:
        return r
    pad = size * 0.24
    canvas.drawRoundRect(
        skia.Rect.MakeXYWH(x - pad, y - 1, w + 2 * pad, h + 2), pad, pad,
        skia.Paint(Color=parse_hex(backing or theme.bg, backing_alpha * a), AntiAlias=True),
    )  # fmt: skip
    cx = x
    for f, pw, (t, col, _) in zip(fonts, widths, parts):
        m = f.getMetrics()
        baseline = y + (h - (m.fDescent - m.fAscent)) / 2 - m.fAscent
        canvas.drawString(t, cx, baseline, f, skia.Paint(Color=parse_hex(col or color or theme.text, a), AntiAlias=True))
        cx += pw
    if bboxes is not None and a > 0.05:
        bboxes.record(label, r, kind="text", font_size=size, check_overlap=check_overlap)
    return r


def draw_leader(
    canvas: skia.Canvas,
    target: tuple[float, float],
    text: str,
    at: tuple[float, float],
    color: str | None = None,
    size: float = 30.0,
    progress: float = 1.0,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
    label: str = "leader",
) -> Rect:
    """Callout for labelled illustrations: a dot on `target`, a leader line that draws in with `progress`,
    and the label beside `at` (the line's elbow). The label sits right of `at` when it is right of the
    target, otherwise left, so text never crosses its own line."""
    a = clamp(alpha)
    col = color or theme.text
    tx, ty = target
    ax, ay = at
    right = ax >= tx
    p = clamp(progress)
    if a > 0.002:
        paint = skia.Paint(Color=parse_hex(col, a), StrokeWidth=2.5, AntiAlias=True, Style=skia.Paint.kStroke_Style,
                           StrokeCap=skia.Paint.kRound_Cap)
        canvas.drawCircle(tx, ty, 6.0, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
        canvas.drawCircle(tx, ty, 6.0, skia.Paint(Color=parse_hex(theme.bg, a), StrokeWidth=2.0, AntiAlias=True,
                                                    Style=skia.Paint.kStroke_Style))
        seg1 = math.hypot(ax - tx, ay - ty)
        tail = 18.0
        total = seg1 + tail
        d = p * total
        if d > 0:
            f = min(1.0, d / max(seg1, 1e-6))
            canvas.drawLine(tx, ty, tx + (ax - tx) * f, ty + (ay - ty) * f, paint)
            if d > seg1:
                ex = ax + (d - seg1) * (1 if right else -1)
                canvas.drawLine(ax, ay, ex, ay, paint)
    font = make_font(size, weight="semibold")
    w = float(font.measureText(text))
    lx = ax + 28.0 if right else ax - 28.0 - w
    return draw_label(canvas, text, lx, ay - size * 0.61, size=size, color=col, alpha=a * clamp(p * 3 - 2),
                      theme=theme, bboxes=bboxes, label=label)


def draw_source(
    canvas: skia.Canvas,
    text: str,
    x: float = SAFE_RECT.x,
    y: float = SAFE_RECT.bottom - 44.0,
    color: str | None = None,
    size: float = 30.0,
    align: str = "left",
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
) -> Rect:
    """Source chip for real data or a cited figure: tinted pill with an accent bar, kept above the safe bottom.

    Give each kind of source its own `color` and keep it the same across the video.
    """
    a = clamp(alpha)
    col = color or theme.green
    font = make_font(size, weight="medium")
    h = size * 1.47
    w = float(font.measureText(text)) + size * 1.2
    if align == "right":
        x -= w
    elif align == "center":
        x -= w / 2
    y = min(y, SAFE_RECT.bottom - h)
    r = Rect(x, y, w, h)
    if a > 0.002:
        canvas.drawRoundRect(r.to_skia(), 10, 10, skia.Paint(Color=parse_hex(col, 0.14 * a), AntiAlias=True))
        canvas.drawRoundRect(skia.Rect.MakeXYWH(x, y, 6, h), 3, 3, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
        metrics = font.getMetrics()
        baseline = y + (h - (metrics.fDescent - metrics.fAscent)) / 2 - metrics.fAscent
        canvas.drawString(text, x + size * 0.67, baseline, font, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
        if bboxes is not None and a > 0.05:
            bboxes.record("source", Rect(x + size * 0.67, y, w - size * 0.67, h), kind="text", font_size=size)
    return r

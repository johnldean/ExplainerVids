"""Two-state question slide: the question with lettered choices, then the answer revealed in place.

The layout is computed once for both states, so revealing the answer moves nothing: the keyed choice turns
green with a check, the others dim, and an optional one-line explanation fades into space already reserved.
Text is set at the largest size pair that fits; if even the smallest does not fit, `layout_question` raises
so the author splits the question instead of shrinking it below the font floor.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import skia

from explainervids.core.easing import clamp, ease_out_cubic
from explainervids.core.layout import BBoxCollector, Rect
from explainervids.core.scene import Scene, SceneContext
from explainervids.primitives.text import wrap_text
from explainervids.theme import DEFAULT_THEME, Theme, make_font, parse_hex

QUESTION_RECT = Rect(96, 168, 1728, 747)
# (stem px, choice px), largest first; the smallest stays at or above the 30 px floor.
SIZES = ((44, 40), (42, 38), (40, 36), (38, 34), (36, 33), (34, 32))
_LH = 1.26


@dataclass
class QuestionLayout:
    rect: Rect
    stem_size: float
    choice_size: float
    stem: list[tuple[str, float, float]] = field(default_factory=list)  # (line, x, top y)
    choices: list[tuple[str, list[tuple[str, float, float]], Rect]] = field(default_factory=list)  # letter, lines, row
    explanation: list[tuple[str, float, float]] = field(default_factory=list)
    height: float = 0.0


def layout_question(
    question: str,
    choices: list[str],
    rect: Rect = QUESTION_RECT,
    explanation: str | None = None,
    sizes: tuple[tuple[float, float], ...] = SIZES,
) -> QuestionLayout:
    """Lay out the stem, lettered choices and the reserved explanation inside `rect` at the largest sizes that fit."""
    for ss, cs in sizes:
        lay = QuestionLayout(rect=rect, stem_size=ss, choice_size=cs)
        y = rect.y
        for ln in wrap_text(question, rect.w, size=ss, weight="semibold"):
            lay.stem.append((ln, rect.x, y))
            y += ss * _LH
        y += cs * 0.9
        badge = cs * 1.6
        tx = rect.x + badge + cs * 0.6
        for i, ch in enumerate(choices):
            lines = []
            top = y
            for ln in wrap_text(ch, rect.x + rect.w - tx - cs * 0.6, size=cs):
                lines.append((ln, tx, y + cs * 0.19))
                y += cs * _LH
            row_h = max(badge, y - top) + cs * 0.4
            lay.choices.append((chr(ord("A") + i), lines, Rect(rect.x, top - cs * 0.2, rect.w, row_h)))
            y = top + row_h + cs * 0.3
        if explanation:
            y += cs * 0.3
            for ln in wrap_text(explanation, rect.w, size=cs):
                lay.explanation.append((ln, rect.x, y))
                y += cs * _LH
        lay.height = y - rect.y
        if lay.height <= rect.h:
            return lay
    raise ValueError(f"Question does not fit in {rect} even at {sizes[-1]} px: split it across slides")


def _mix(c0: str, c1: str, t: float) -> str:
    a, b = parse_hex(c0), parse_hex(c1)
    ch = [round(((a >> k) & 255) * (1 - t) + ((b >> k) & 255) * t) for k in (16, 8, 0)]
    return "#{:02X}{:02X}{:02X}".format(*ch)


def _line(canvas: skia.Canvas, s: str, x: float, y: float, size: float, color: str, weight: str, a: float,
          bboxes: BBoxCollector | None, label: str) -> None:
    font = make_font(size, weight=weight)
    canvas.drawString(s, x, y + size * 0.95, font, skia.Paint(Color=parse_hex(color, a), AntiAlias=True))
    if bboxes is not None and a > 0.05:
        bboxes.record(label, Rect(x, y, float(font.measureText(s)), size * 1.22), kind="text", font_size=size)


def draw_question(
    canvas: skia.Canvas,
    lay: QuestionLayout,
    reveal: float = 0.0,
    answer: int | None = None,
    header: str | None = None,
    place: str | None = None,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
) -> None:
    """Draw a laid-out question. `reveal` 0 shows the question; 1 shows the answer state (keyed `answer` green
    with a check, other choices dimmed, explanation shown). Values between cross-fade."""
    a = clamp(alpha)
    if a <= 0.002:
        return
    rv = clamp(reveal)
    r = lay.rect
    if header:
        _line(canvas, header, r.x, 92, 34, theme.amber, "semibold", a, bboxes, "q:header")
    if place:
        f = make_font(30)
        _line(canvas, place, r.x + r.w - float(f.measureText(place)), 96, 30, theme.text_muted, "regular", a, bboxes,
              "q:place")
    for ln, x, y in lay.stem:
        _line(canvas, ln, x, y, lay.stem_size, theme.text, "semibold", a, bboxes, "q:stem")
    cs = lay.choice_size
    badge = cs * 1.6
    for i, (letter, lines, row) in enumerate(lay.choices):
        keyed = answer is not None and i == answer
        if keyed and rv > 0:
            canvas.drawRoundRect(row.to_skia(), 14, 14, skia.Paint(Color=parse_hex(theme.green, 0.14 * rv * a), AntiAlias=True))
        target = theme.green if keyed else theme.text_dim
        col = _mix(theme.text, target, rv) if answer is not None else theme.text
        bx, by = row.x + cs * 0.3, row.y + cs * 0.2
        bp = skia.Paint(Color=parse_hex(theme.surface_hi, a), AntiAlias=True)
        canvas.drawRoundRect(skia.Rect.MakeXYWH(bx, by, badge, badge), badge * 0.3, badge * 0.3, bp)
        if keyed and rv > 0:
            canvas.drawRoundRect(skia.Rect.MakeXYWH(bx, by, badge, badge), badge * 0.3, badge * 0.3,
                                 skia.Paint(Color=parse_hex(theme.green, rv * a), AntiAlias=True))  # fmt: skip
        if keyed and rv >= 0.5:
            check = skia.Path()
            check.moveTo(bx + badge * 0.27, by + badge * 0.52)
            check.lineTo(bx + badge * 0.44, by + badge * 0.69)
            check.lineTo(bx + badge * 0.75, by + badge * 0.33)
            canvas.drawPath(check, skia.Paint(Color=parse_hex(theme.bg, a), StrokeWidth=badge * 0.11, AntiAlias=True,
                                              Style=skia.Paint.kStroke_Style, StrokeCap=skia.Paint.kRound_Cap,
                                              StrokeJoin=skia.Paint.kRound_Join))  # fmt: skip
        else:
            f = make_font(cs, weight="bold")
            canvas.drawString(letter, bx + (badge - float(f.measureText(letter))) / 2, by + badge * 0.5 + cs * 0.36, f,
                              skia.Paint(Color=parse_hex(theme.text, a), AntiAlias=True))  # fmt: skip
        for ln, x, y in lines:
            _line(canvas, ln, x, y, cs, col, "regular", a, bboxes, "q:choice")
    ea = a * ease_out_cubic(rv)
    for ln, x, y in lay.explanation:
        _line(canvas, ln, x, y, cs, theme.text_muted, "regular", ea, bboxes, "q:explain")


def question_scene(
    ctx: SceneContext,
    question: str,
    choices: list[str],
    answer: int | None,
    reveal_cue: str,
    header: str | None = None,
    place: str | None = None,
    explanation: str | None = None,
    background=None,
) -> Scene:
    """A whole question slide scene: the question until `reveal_cue` starts, then the answer state.

    `background(canvas, theme)` draws the backdrop (default: the engine's `draw_bg`).
    """
    from explainervids.primitives.shapes import draw_bg

    lay = layout_question(question, choices, explanation=explanation)
    scene = Scene(ctx, continuous=False)
    scene.mark_cue_active(reveal_cue, dur=0.4)

    def render(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        (background or (lambda c, th: draw_bg(c, theme=th)))(canvas, ctx.theme)
        rv = clamp((t - ctx.at(reveal_cue)) / 0.3)
        draw_question(canvas, lay, rv, answer, header=header, place=place, theme=ctx.theme, bboxes=bboxes)

    scene.on_draw(render)
    return scene

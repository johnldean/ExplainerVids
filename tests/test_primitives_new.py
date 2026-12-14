"""Annotation, map, dial, and question-slide primitives."""

from __future__ import annotations

import numpy as np
import pytest

from explainervids.core.backend import RenderBackend
from explainervids.core.layout import BBoxCollector, Rect
from explainervids.primitives import (
    MapView,
    dial_angle,
    draw_basemap,
    draw_dial,
    draw_label,
    draw_leader,
    draw_place,
    draw_question,
    draw_scale_bar,
    draw_source,
    draw_svg,
    hillshade,
    layout_question,
)

SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">
<rect x="0" y="0" width="200" height="100" fill="#FF0000"/></svg>"""


def test_svg_fits_and_draws(tmp_path) -> None:
    p = tmp_path / "box.svg"
    p.write_text(SVG)
    with RenderBackend(400, 400, mode="cpu") as be:
        be.canvas.clear(0xFF000000)
        r = draw_svg(be.canvas, p, Rect(0, 0, 400, 400))
        px = be.rgba_array()
    assert (r.w, r.h) == (400, 200) and r.y == 100
    assert tuple(px[200, 200][:3]) == (255, 0, 0) and tuple(px[20, 200][:3]) == (0, 0, 0)


def test_mapview_true_aspect_and_roundtrip() -> None:
    mv = MapView(Rect(0, 0, 1000, 1000), -124, -118, 36, 40)
    x, y = mv.xy(-121, 38)
    assert (round(x), round(y)) == (500, 500)
    lon, lat = mv.lonlat(*mv.xy(-122.25, 37.5))
    assert abs(lon + 122.25) < 1e-9 and abs(lat - 37.5) < 1e-9
    # One degree of latitude is 60 NM; a degree of longitude is shorter by cos(lat).
    assert abs(mv.px_per_nm() * 60 - mv.s) < 1e-9
    assert mv.contains(-121, 38) and not mv.contains(-130, 38)


def test_basemap_relief_places_and_labels_draw() -> None:
    land = {"type": "Polygon", "coordinates": [[[-123, 37], [-119, 37], [-119, 39], [-123, 39], [-123, 37]]]}
    z = np.zeros((50, 60))
    z[10:40, 20:50] = 1500.0
    relief = hillshade(z, (-124, -118, 36, 40))
    assert relief[0].width() == 60 and relief[0].height() == 50
    bb = BBoxCollector()
    with RenderBackend(1920, 1080, mode="cpu") as be:
        mv = MapView(Rect(96, 120, 1000, 760), -124, -118, 36, 40)
        draw_basemap(be.canvas, mv, land=land, borders=[land], relief=relief)
        r = draw_place(be.canvas, mv, -121, 38, "Truckee", value="30.12", bboxes=bb)
        draw_scale_bar(be.canvas, mv, 50, 140, 820, bboxes=bb)
        draw_label(be.canvas, "label", 1200, 300, bboxes=bb)
        draw_leader(be.canvas, (1300, 500), "callout", (1500, 400), bboxes=bb)
        s = draw_source(be.canvas, "Source: test", bboxes=bb)
    assert r.w > 0 and s.bottom <= 945.0 + 1e-6
    assert {b.label for b in bb.records} >= {"place", "scale", "label", "leader", "source"}


def test_dial_angles() -> None:
    assert dial_angle(0, 0, 1000) == 0
    assert dial_angle(1250, 0, 1000) == pytest.approx(90.0)  # full dials wrap like altimeter hands
    assert dial_angle(300, 0, 200, start=10, sweep=320) == 330  # partial dials clamp
    with RenderBackend(800, 800, mode="cpu") as be:
        draw_dial(be.canvas, 400, 400, 300, 0, 1000, needles=[(5480, 0.8, 10), (548, 0.5, 14)], major=100,
                  numerals=100, numeral_fmt=lambda v: f"{int(v / 100)}", caption="ALT")


def test_question_layout_is_stable_and_refuses_overflow() -> None:
    lay = layout_question("Which way?", ["Left", "Right", "Up"], explanation="Right is right.")
    assert lay.stem_size == 44 and len(lay.choices) == 3 and lay.explanation
    bb0, bb1 = BBoxCollector(), BBoxCollector()
    with RenderBackend(1920, 1080, mode="cpu") as be:
        draw_question(be.canvas, lay, 0.0, 1, header="Practice", bboxes=bb0)
        draw_question(be.canvas, lay, 1.0, 1, header="Practice", bboxes=bb1)
    rects0 = [(b.label, b.rect.x, b.rect.y) for b in bb0.records if b.label != "q:explain"]
    rects1 = [(b.label, b.rect.x, b.rect.y) for b in bb1.records if b.label != "q:explain"]
    assert rects0 == rects1  # revealing the answer moves nothing
    with pytest.raises(ValueError):
        layout_question("word " * 400, ["a", "b"])

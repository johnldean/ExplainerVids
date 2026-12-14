"""Unit and integration tests for ExplainerVids."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import skia

from explainervids.audio.timeline import build_timeline
from explainervids.audio.tts import apply_pronounce, synthesize_project, trim_silence
from explainervids.audio.verify import evaluate_transcript
from explainervids.core.backend import RenderBackend
from explainervids.core.layout import BBoxCollector, Rect, SAFE_RECT
from explainervids.core.scene import Scene, SceneContext
from explainervids.core.verify_layout import check_project_layout, check_scene_layout
from explainervids.primitives.shapes import draw_bg, draw_card
from explainervids.primitives.text import draw_text, draw_title
from explainervids.render.assemble import assemble_video
from explainervids.render.engine import make_scene_loader, render_project
from explainervids.render.preview import render_previews
from explainervids.script import parse_script


def test_parse_script_and_estimate(tmp_path: Path) -> None:
    script_file = tmp_path / "SCRIPT.md"
    script_file.write_text(
        """# Test Video

Title: **Test Explainer**
Speed: 1.1

---

# Chapter 1. Intro

## S01 Opening

VISUAL: Simple title card.

- `s01.1` NARRATOR: Hello world, this is a concise test of the script parser.
- `s01.2` HOLD 0.5: pause
""",
        encoding="utf-8",
    )
    doc = parse_script(script_file)
    assert doc.title == "Test Explainer"
    assert len(doc.chapters) == 1
    assert len(doc.scenes) == 1
    assert len(doc.speech_cues) == 1
    assert doc.word_count() == 11
    est = doc.estimate_seconds(speed=1.1)
    assert 3.0 < est < 12.0


def test_rgba_byte_order_cpu_backend() -> None:
    backend = RenderBackend(width=64, height=64, mode="cpu")
    try:
        c = backend.canvas
        c.clear(skia.Color(255, 10, 20, 255))
        raw = np.frombuffer(backend.rgba_bytes(), dtype=np.uint8).reshape((64, 64, 4))
        assert tuple(int(v) for v in raw[10, 10]) == (255, 10, 20, 255)
    finally:
        backend.close()


def test_layout_verifier_catches_overlap_and_safe_zone() -> None:
    scene_data = {
        "id": "S01",
        "title": "Test",
        "chapter_index": 1,
        "chapter_title": "Intro",
        "start": 0.0,
        "end": 2.0,
        "duration": 2.0,
        "cues": [
            {"id": "s01.1", "kind": "speech", "start": 0.2, "end": 1.6, "duration": 1.4, "local_start": 0.2, "local_end": 1.6, "text": "Hi"}
        ],
    }
    timeline = {"duration": 2.0, "fps": 30, "chapters": [{"index": 1, "title": "Intro", "start": 0.0, "end": 2.0}], "scenes": [scene_data]}
    ctx = SceneContext("S01", scene_data, timeline)

    # Intentional overlap + below safe zone + tiny font
    bad_scene = Scene(ctx, continuous=False)

    def draw_bad(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        draw_bg(canvas)
        draw_text(canvas, "Overlap A", x=200, y=300, size=34, bboxes=bboxes, group="g1")
        draw_text(canvas, "Overlap B", x=210, y=305, size=34, bboxes=bboxes, group="g2")
        draw_text(canvas, "Too low and tiny", x=200, y=960, size=20, bboxes=bboxes, group="g3")

    bad_scene.on_draw(draw_bad)
    report = check_scene_layout(bad_scene, ctx, timeline)
    kinds = {v["kind"] for v in report["violations"]}
    assert not report["ok"]
    assert "overlap" in kinds
    assert "safe_zone" in kinds
    assert "font_size" in kinds


def test_pronounce_and_whisper_evaluator() -> None:
    spoken = apply_pronounce("SkSL runs on GPU.", {"SkSL": "S K S L", "GPU": "G P U"})
    assert "S K S L" in spoken and "G P U" in spoken
    ev = evaluate_transcript("GPU SkSL renders at 130 fps.", "g p u s k s l renders at one hundred thirty frames per second")
    assert ev["passed"] is True
    assert ev["wer"] == 0.0


def test_end_to_end_silent_pipeline_and_dedup(tmp_path: Path) -> None:
    proj = tmp_path / "mini"
    (proj / "scenes").mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"slug": "mini-test", "title": "Mini Test", "fps": 30, "speed": 1.1}),
        encoding="utf-8",
    )
    (proj / "SCRIPT.md").write_text(
        """# Mini Test

Title: **Mini Test**

---

# Chapter 1. Basics

## S01 Static and Dynamic

- `s01.1` NARRATOR: One short spoken sentence to verify end to end rendering.
- `s01.2` HOLD 1.0: static hold
""",
        encoding="utf-8",
    )
    (proj / "scenes" / "s01_basics.py").write_text(
        """from explainervids.core.layout import Rect, SAFE_RECT
from explainervids.core.scene import Scene
from explainervids.primitives import draw_bg, draw_card, draw_title

SCENE_ID = "S01"

def build_scene(ctx):
    scene = Scene(ctx, continuous=False)
    scene.mark_active(0.0, 0.6)

    def render(canvas, t, bboxes):
        p = ctx.progress(t, "s01.1", dur=0.5)
        draw_bg(canvas, theme=ctx.theme)
        draw_title(canvas, "Mini Integration Test", progress=p, alpha=p, theme=ctx.theme, bboxes=bboxes, group="hdr")
        draw_card(canvas, Rect(SAFE_RECT.x, 260, 800, 260), title="Card", body="Clean layout.", accent=ctx.theme.blue, progress=p, alpha=p, theme=ctx.theme, bboxes=bboxes, group="card")

    scene.on_draw(render)
    return scene
""",
        encoding="utf-8",
    )

    synthesize_project(proj, backend="silent", workers=1)
    timeline = build_timeline(proj)
    loader = make_scene_loader(proj)
    layout_rep = check_project_layout(proj, timeline, loader)
    assert layout_rep["ok"] is True

    prev = render_previews(proj, timeline, make_sheet=True, backend_mode="cpu")
    assert Path(prev["sheet"]).is_file()

    r1 = render_project(proj, timeline, jobs=1, backend_mode="cpu", preset="ultrafast")
    assert r1["scenes"][0]["static_frames"] > 0
    assert (proj / "build" / "video" / "S01.mp4").is_file()

    # Incremental cache hit check
    r2 = render_project(proj, timeline, jobs=1, backend_mode="cpu", preset="ultrafast")
    assert r2["scenes"][0]["cached"] is True

    asm = assemble_video(proj, timeline, strict_check=True)
    assert asm["check"]["passed"] is True
    assert Path(asm["output"]).is_file()
    assert (proj / "out" / "mini-test.vtt").is_file()
    assert (proj / "out" / "mini-test.srt").is_file()


def test_question_stops_stay_in_their_chapter(tmp_path: Path) -> None:
    script_file = tmp_path / "SCRIPT.md"
    script_file.write_text(
        """Title: **Stops**

---

# Chapter 1. Pressure

## S10 Teach
- `s10.1` NARRATOR: One.

# Quiz

## S11 Practice one
- `s11.1` NARRATOR: Two.

# Chapter 1. Pressure

## S12 Teach more
- `s12.1` NARRATOR: Three.

# Chapter 2. Compass

## S20 Teach
- `s20.1` NARRATOR: Four.
""",
        encoding="utf-8",
    )
    doc = parse_script(script_file)
    assert [(c.title, c.number) for c in doc.chapters] == [("Pressure", 1), ("Compass", 2)]
    assert [(s.id, s.chapter_index, s.stop) for s in doc.scenes] == [("S10", 1, 0), ("S11", 1, 1), ("S12", 1, 0), ("S20", 2, 0)]

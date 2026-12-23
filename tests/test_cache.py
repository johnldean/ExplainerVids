"""Render-cache invalidation: a scene redraws only when its own inputs change."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from explainervids.audio.timeline import build_timeline
from explainervids.audio.tts import synthesize_project
from explainervids.core.backend import RenderBackend
from explainervids.render.engine import build_scene_instance, render_project

SCRIPT = """Title: **Cache Test**

---

# Chapter 1. One

## S01 Data scene
- `s01.1` NARRATOR: First scene reads a data file.
- `s01.2` HOLD {hold}: pause

# Chapter 2. Two

## S02 Helper scene
- `s02.1` NARRATOR: Second scene imports a project helper.
"""

S01 = """import json
from pathlib import Path
from lib import common  # noqa: F401
from explainervids.core.scene import Scene
from explainervids.primitives import draw_bg, draw_title

def build_scene(ctx):
    data = json.loads((Path(__file__).resolve().parents[1] / "data" / "values.json").read_text())
    scene = Scene(ctx, continuous=False).mark_static()

    def render(canvas, t, bboxes):
        draw_bg(canvas, theme=ctx.theme)
        draw_title(canvas, data["title"], theme=ctx.theme)

    scene.on_draw(render)
    return scene
"""

S02 = """from explainervids.core.scene import Scene
from explainervids.primitives import draw_bg
from lib import common, helper

label = helper.label

def build_scene(ctx):
    scene = Scene(ctx, continuous=False).mark_static()

    def render(canvas, t, bboxes):
        draw_bg(canvas, theme=ctx.theme)
        label(canvas, ctx)

    scene.on_draw(render)
    return scene
"""

HELPER = """from explainervids.primitives import draw_title

def label(canvas, ctx):
    draw_title(canvas, "{text}", theme=ctx.theme)
"""


def _project(tmp_path: Path) -> Path:
    proj = tmp_path / "cache"
    for d in ("scenes", "lib", "data"):
        (proj / d).mkdir(parents=True)
    (proj / "project.json").write_text(json.dumps({"slug": "cache-test", "title": "Cache Test"}), encoding="utf-8")
    (proj / "SCRIPT.md").write_text(SCRIPT.format(hold="0.5"), encoding="utf-8")
    (proj / "scenes" / "s01_data.py").write_text(S01, encoding="utf-8")
    (proj / "scenes" / "s02_helper.py").write_text(S02, encoding="utf-8")
    # No __init__.py: `lib` is a namespace package, as in most projects.
    (proj / "lib" / "common.py").write_text("X = 1\n", encoding="utf-8")
    (proj / "lib" / "helper.py").write_text(HELPER.format(text="Helper v1"), encoding="utf-8")
    (proj / "data" / "values.json").write_text(json.dumps({"title": "Data v1"}), encoding="utf-8")
    synthesize_project(proj, backend="silent", workers=1)
    return proj


def _modes(res: dict) -> dict[str, str]:
    return {s["id"]: "cached" if s["cached"] else ("bar" if s["bar_only"] else "redraw") for s in res["scenes"]}


def _render(proj: Path) -> dict[str, str]:
    tl = build_timeline(proj)
    return _modes(render_project(proj, tl, jobs=1, backend_mode="cpu", preset="ultrafast"))


def test_cache_redraws_only_changed_inputs(tmp_path: Path) -> None:
    proj = _project(tmp_path)
    assert _render(proj) == {"S01": "redraw", "S02": "redraw"}
    assert _render(proj) == {"S01": "cached", "S02": "cached"}

    # A shared project module changes: only the scene that imports it redraws.
    (proj / "lib" / "helper.py").write_text(HELPER.format(text="Helper v2"), encoding="utf-8")
    assert _render(proj) == {"S01": "cached", "S02": "redraw"}

    # A module both scenes import changes: both redraw, though the second reuses the first's import in-process.
    (proj / "lib" / "common.py").write_text("X = 2\n", encoding="utf-8")
    assert _render(proj) == {"S01": "redraw", "S02": "redraw"}

    # A data file the scene read changes: only that scene redraws.
    (proj / "data" / "values.json").write_text(json.dumps({"title": "Data v2"}), encoding="utf-8")
    assert _render(proj) == {"S01": "redraw", "S02": "cached"}

    # S01 gets longer: it redraws; S02 only moves, so it keeps its body and gets a new top bar.
    (proj / "SCRIPT.md").write_text(SCRIPT.format(hold="1.5"), encoding="utf-8")
    assert _render(proj) == {"S01": "redraw", "S02": "bar"}

    # Touching a file without changing it costs nothing.
    (proj / "lib" / "helper.py").write_text(HELPER.format(text="Helper v2"), encoding="utf-8")
    assert _render(proj) == {"S01": "cached", "S02": "cached"}


def test_top_bar_matches_body_colors(tmp_path: Path) -> None:
    proj = _project(tmp_path)
    _render(proj)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(proj / "build/video/S02.mp4"), "-frames:v", "1", "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    img = np.frombuffer(raw, dtype=np.uint8).reshape(1080, 1920, 3).astype(int)
    # The same frame drawn in one piece (body + bar) by the preview path.
    tl = json.loads((proj / "build/timeline.json").read_text())
    scene = build_scene_instance(proj, tl["scenes"][1], tl)
    with RenderBackend(1920, 1080, mode="cpu") as be:
        scene.draw(be.canvas, 0.0, None)
        ref = be.rgba_array()[:, :, :3].astype(int)
    for y, x in ((4, 1900), (30, 20), (90, 1900), (600, 960)):
        assert np.abs(img[y, x] - ref[y, x]).max() <= 3, (y, x, img[y, x], ref[y, x])


def test_top_bar_keeps_every_frame(tmp_path: Path) -> None:
    """Every scene video has exactly its timeline's frames, or picture and sound drift apart."""
    from explainervids.render.engine import _composite

    for n in (30, 31, 32, 33, 204):
        body = tmp_path / f"{n}.mkv"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=navy:s=640x360:r=30", "-frames:v", str(n), "-c:v", "libx264", str(body)], check=True)
        out = tmp_path / f"{n}.mp4"
        scene = {"id": "S01", "start": 0.0, "end": n / 30, "duration": n / 30, "frames": n, "cues": []}
        timeline = {"duration": n / 30, "fps": 30, "chapters": [{"index": 1, "number": 1, "title": "One", "start": 0.0, "end": n / 30}], "scenes": [scene], "stops": []}
        job = dict(scene_id="S01", width=640, fps=30, out_mp4=str(out), body_path=str(body), preset="ultrafast", crf=30)
        _composite(job, timeline, scene, {"show": True})
        got = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True).stdout.strip()
        assert int(got) == n

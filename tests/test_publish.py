"""Caption options, stop chapter names, and the publish export."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from explainervids.audio.timeline import build_timeline
from explainervids.audio.tts import synthesize_project
from explainervids.render.assemble import assemble_video
from explainervids.render.engine import render_project
from explainervids.render.export import export_project, resolve_stills

SCRIPT = """Title: **Publish Test**

---

# Chapter 1. Pressure

## S10 Teach
- `s10.1` NARRATOR: Pressure falls with height.

# Q

## S11 Practice one
- `s11.1` NARRATOR: Read the question on screen.

# Chapter 1. Pressure

## S19 Card
CAPTIONS: off
- `s19.1` NARRATOR: Here is the card.
- `s19.card` HOLD 1.0: card
"""

SCENE = """from explainervids.core.scene import Scene
from explainervids.primitives import draw_bg, draw_title

def build_scene(ctx):
    scene = Scene(ctx).mark_static()

    def render(canvas, t, bboxes):
        draw_bg(canvas, theme=ctx.theme)
        draw_title(canvas, ctx.title, theme=ctx.theme)

    scene.on_draw(render)
    return scene
"""


def test_captions_chapters_and_export(tmp_path: Path) -> None:
    proj = tmp_path / "pub"
    (proj / "scenes").mkdir(parents=True)
    cfg = {
        "slug": "pub-test",
        "title": "Publish Test",
        "captions": {"stops": False},
        "stop_name": "Practice",
        "export": {"dir": "out_web", "name": "lesson", "stills": {"cards/ch{chapter}.png": "*.card+0.5"}},
    }
    (proj / "project.json").write_text(json.dumps(cfg), encoding="utf-8")
    (proj / "SCRIPT.md").write_text(SCRIPT, encoding="utf-8")
    for sid in ("s10", "s11", "s19"):
        (proj / "scenes" / f"{sid}.py").write_text(SCENE, encoding="utf-8")

    synthesize_project(proj, backend="silent", workers=1)
    tl = build_timeline(proj)
    caps = {c["id"]: c["caption"] for s in tl["scenes"] for c in s["cues"] if c["kind"] == "speech"}
    assert caps == {"s10.1": True, "s11.1": False, "s19.1": False}
    vtt = (proj / "out" / "pub-test.vtt").read_text()
    assert "Pressure falls" in vtt and "question" not in vtt and "card" not in vtt

    assert resolve_stills(tl, {"cards/ch{chapter}.png": "*.card+0.5"}) == [
        ("cards/ch1.png", tl["scenes"][2]["cues"][1]["start"] + 0.5)
    ]

    render_project(proj, tl, jobs=1, backend_mode="cpu", preset="ultrafast")
    assemble_video(proj, tl, strict_check=False)
    res = export_project(proj, tl)
    out = proj / "out_web"
    for rel in ("lesson.mp4", "lesson.vtt", "poster.png", "cards/ch1.png"):
        assert (out / rel).is_file() and (out / rel).stat().st_size > 0, rel
    assert res["stills"] == ["cards/ch1.png"]
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_chapters", "-of", "json", str(out / "lesson.mp4")],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    titles = [c["tags"]["title"] for c in json.loads(probe.stdout)["chapters"]]
    assert titles == ["1. Pressure", "Practice 1", "1. Pressure"]

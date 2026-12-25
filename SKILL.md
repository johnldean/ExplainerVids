---
name: explainer-vids
description: Create, revise, or review narrated animated technical explainer videos using ExplainerVids, a GPU-accelerated Skia and SkSL video engine built for speed and optimized for AI agents.
---

# ExplainerVids Agent Skill

Use **ExplainerVids** to build crisp 1080p 30 fps narrated animated explainer videos from a single `SCRIPT.md` source of truth. It is built for speed and follows the **80/20 rule**: by default, ship clear, engaging explainers in minutes instead of chasing perfection; when the user asks for higher craft, iterate deeply on specific scenes in seconds without rebuilding untouched parts.

## What makes a good explainer

1. **Use the minimum words needed to explain the idea.** Cut fluff, filler sentences, subtitles, redundant badges, and extra captions both on screen and in narration. Extra words force viewers to read instead of understand. Let clean visuals carry the idea and keep labels to one to four words whenever possible.
2. **Follow the 80/20 rule by default; polish deeply when asked.** Aim for immediate clarity and strong intuition in one fast pass rather than chasing perfection on the first try. Save multi-pass polish, custom artwork, and per-beat tuning for when the user asks to refine a video.
3. **Every animation and visual effect must have explanatory power.** Inspired by 3Blue1Brown (and the Manim philosophy of programmatic visual explanation), motion, curves, and shaders exist strictly to illuminate a mechanism. Never add decorative sine waves, glowing dots, or background effects just for show; if a viewer cannot tell what a graphic represents in two seconds, cut it or make its meaning obvious.
4. **Draw recognizable things in real-world proportions.** When depicting physical objects, hardware, or familiar systems (an airplane, a camera, a filmstrip, a ship, a server rack, a map), proportion them like the real thing humans immediately recognize, not generic rectangles sized by how much text fits inside.
5. **Intuition first, then mechanics, then measured numbers.** Open with a mental picture anyone can grasp without jargon, define every term before leaning on it, and back claims with consistent measured numbers, units, and baselines. Label schematic sketches clearly so they are never mistaken for measured data.
6. **One concept per beat, obvious reading order, generous whitespace.** Group related items with alignment and spacing before drawing borders or boxes. Keep essential text `>= 30 px` and strictly inside `SAFE_RECT` (`y <= 945`) so paused player controls never cover it.
7. **Sync motion tightly to the voice.** Highlight or animate the exact element the narrator is naming on that beat, and let the frame hold still when the viewer needs a moment to absorb a point.

## Two operating modes

1. **Fast Default (80/20 Mode):**
   1. Lock `FACTS.md` and `SCRIPT.md`, check runtime with `explainervids estimate`, run `tts` + `verify` + `timeline`, author scenes (in parallel across subagents for 6+ scenes), run `check` (`~0.1s`), render + assemble, and inspect `build/preview/final_sheet.png`.
   2. Prioritizes clear mental models, zero overlaps, accurate audio, and fast turnaround.
2. **Deep Polish Mode (When the user asks):**
   1. Run `explainervids preview <dir> --all` to inspect every cue beat.
   2. Refine visual metaphors, custom proportional silhouettes, pacing, and transitions on targeted scenes.
   3. Because scenes are independently cached and assembled with `ffmpeg -c:v copy`, editing one scene rebuilds in a few seconds without touching the rest of the video. A scene's body redraws only when its own inputs change (its file, the modules and data files it read, its cues and length); a timing change elsewhere only re-encodes its top bar from the cached lossless body in `build/video/body/`. Files opened outside Python `open()` or Skia's loaders need `note_dependency(path)` (`from explainervids.core import note_dependency`), and scenes must not read absolute times from `ctx.timeline`.

## Fast workflow (overlap audio + parallelize scenes)

1. **Scaffold a project:**
   ```bash
   uv run explainervids init my-video --title "My Technical Explainer"
   ```
2. **Lock facts and script first:**
   1. Record source-backed numbers in `FACTS.md`.
   2. Write `SCRIPT.md` using `# Chapter N. Title`, `## S01 Scene Name`, `VISUAL: ...`, ``- `s01.1` NARRATOR: ...``, and ``- `s01.2` HOLD 0.5: note``.
   3. Check duration **before** running TTS:
      ```bash
      uv run explainervids estimate my-video
      ```
3. **Synthesize, verify, and lock timing early:**
   ```bash
   uv run explainervids tts my-video
   uv run explainervids verify my-video
   uv run explainervids timeline my-video
   ```
   1. Only add `"pronounce"` overrides in `project.json` when Whisper flags a real mispronunciation (avoid punctuation like `"A. I."` that inserts pauses; Kokoro already pronounces common acronyms like `AI` naturally).
   2. Add harmless ASR spelling equivalents to `verify_equiv.json` when needed. Unchanged lines stay SHA1-cached.
4. **Author scenes cleanly (and in parallel for longer videos):**
   1. Once `build/timeline.json` exists, each `scenes/sXX_*.py` file is independent; fan out across 3 to 4 parallel subagents for 6+ scene videos.
   2. Sync animations to cue IDs (`ctx.progress(t, "s01.1")`, `ctx.at("s01.2")`, `ctx.span(t, "s01.1", "s01.2")`) instead of hardcoded seconds.
   3. For scenes without continuous motion, set `Scene(ctx, continuous=False)` and call `scene.mark_cue_active("s01.1", dur=1.2)` so static-frame deduplication skips redrawing unchanged holds.
5. **Verify layout and inspect the rendered sheet:**
   ```bash
   uv run explainervids check my-video               # ~0.1s overlap, safe-zone, font-floor check
   uv run explainervids render my-video
   uv run explainervids assemble my-video
   uv run explainervids preview my-video --from-mp4  # 1 settled frame per scene from final MP4
   ```
   Or run the streamlined pipeline in one shot with `uv run explainervids build my-video`. Use `explainervids preview my-video --all` only when doing Deep Polish on specific beats. Always visually inspect `build/preview/final_sheet.png` and note whether audio was machine-verified only or human-listened.

## Scene authoring quick reference

Each file in `scenes/` exports `SCENE_ID = "S01"` and `build_scene(ctx: SceneContext) -> Scene`:

```python
import skia
from explainervids.core.layout import BBoxCollector, Rect, SAFE_RECT
from explainervids.core.scene import Scene, SceneContext
from explainervids.primitives import (
    draw_bg, draw_title, draw_card, draw_arrow, draw_bar_chart,
    draw_flow_diagram, draw_code_block, draw_callout, draw_badge,
    draw_counter, draw_equation, draw_line_plot, draw_stacked_bar,
    draw_axes_2d, draw_transform_grid, draw_focus_ring, ShaderLayer,
    draw_image, draw_svg, draw_label, draw_leader, draw_source,       # figures, labels, callouts, source chips
    MapView, load_geojson, draw_basemap, hillshade, load_relief, draw_place, draw_scale_bar,  # maps
    draw_dial, layout_question, draw_question, question_scene,       # instrument dials, quiz slides
    data_texture, texture_shader,                                    # arrays and images as inputs to ShaderLayer(children=...)
)

SCENE_ID = "S01"

def build_scene(ctx: SceneContext) -> Scene:
    scene = Scene(ctx, continuous=False)
    scene.mark_cue_active("s01.1", dur=1.2)

    def render(canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None) -> None:
        th = ctx.theme
        draw_bg(canvas, theme=th)
        p = ctx.progress(t, "s01.1", dur=0.55)
        draw_title(canvas, "Direct paint wins", progress=p, alpha=p, theme=th, bboxes=bboxes)
        chart_area = Rect(SAFE_RECT.x, 230, SAFE_RECT.w, 640)
        draw_bar_chart(
            canvas, chart_area,
            labels=["Browser", "Direct"], values=[15.0, 132.0],
            colors=[th.coral, th.green], y_max=150.0, y_fmt="{:.0f} fps",
            horizontal=True, highlight_index=1, progress=p, alpha=p, theme=th,
        )

    scene.on_draw(render)
    return scene
```

`ctx` also gives `ctx.chapter_number` and, in a question stop, `ctx.stop`, `ctx.stop_slide` and `ctx.stop_slides` (use these instead of parsing `SCRIPT.md`, which would make every scene depend on the whole script).

### Visual design defaults

1. **Warm-neutral editorial dark theme (`dark`, default):** `#141414` canvas, `#1E1C1C` quiet surfaces, `#F5F5F4` / `#BCBDB9` typography, Sky (`#7CD8F6`), Grass (`#67D391`), Sunlight (`#FFC368`), and Coral (`#E85F4F`) accents, borderless two-tone status pills (`draw_badge(..., status="safe"|"info"|"caution"|"danger", dot=True)`), and auto-cached IBM Plex Sans + IBM Plex Mono. Set `"theme": "light"` in `project.json` for a warm-paper light theme (`#F2F1F0` / `#FAFAFA` / `#1E1C1C`).
2. **Canvas, top timeline, and safe zone:** 1920x1080 at 30 fps; top chapter timeline (`y = 0..68`) automatically displays every `# Chapter` heading from `SCRIPT.md` in proportion to duration, labelled with its number and name. A `# Quiz`, `# Q`, `# Practice` or `# Question break` heading starts a question stop: its scenes stay in the current chapter and show as an amber mark on the rail, not a new segment. Repeat the chapter heading after a stop to resume that chapter. Keep all essential text `>= 30 px` inside `SAFE_RECT` (`y = 92..945`).

## CLI commands

1. `explainervids info`: Show Skia version, GPU EGL status, FFmpeg version, and model cache state.
2. `explainervids init <dir> --title "..."`: Create a starter project.
3. `explainervids estimate <dir>`: Predict runtime from `SCRIPT.md` word count before TTS.
4. `explainervids tts <dir> [--workers N] [--backend kokoro|silent]`: Parallel cached narration synthesis.
5. `explainervids verify <dir> [--workers N]`: Two-pass faster-whisper listening verification.
6. `explainervids timeline <dir>`: Build `timeline.json`, `narration.wav`, `.vtt`/`.srt` captions, and FFmpeg chapters. A `CAPTIONS: off` line under a scene heading, or `"captions": {"stops": false}` in `project.json`, leaves those lines out of the captions; `"stop_name": "Practice"` names bare stop headings "Practice 1", "Practice 2" in the chapter list.
7. `explainervids check <dir>`: Fast (`~0.1s`) overlap, safe-zone, and font-floor verification.
8. `explainervids preview <dir> [--scene S01] [--all] [--from-mp4]`: Hero stills and contact sheets.
9. `explainervids render <dir> [--scenes S01] [--jobs N] [--backend auto|gpu|cpu] [--preset veryfast]`: Parallel scene rendering.
10. `explainervids assemble <dir>`: Instant `-c:v copy` mux, poster extraction, and `final_check.json`.
11. `explainervids build <dir>`: Streamlined end-to-end pipeline with stage timing report.
12. `explainervids export <dir> [--out DIR] [--name NAME]`: Publish folder with `<name>.mp4` (chapters), `<name>.vtt`, `poster.png` and stills set in `project.json`, e.g. `"export": {"dir": "out_web", "name": "lesson", "stills": {"cards/ch{chapter}.png": "*.card+2"}}` (cue id or glob, plus seconds).

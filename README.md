# ExplainerVids

**A fast, GPU-accelerated Skia + SkSL explainer video engine built for speed (80/20 by default, deep polish on request) and optimized for AI agents.**

ExplainerVids turns a single Markdown script (`SCRIPT.md`) and concise declarative Python scenes into 1080p 30 fps narrated animated explainer videos with chapters, word-for-word `.vtt`/`.srt` captions, automated listening checks, and sub-second layout verification. By default, it prioritizes fast, clear videos in minutes rather than chasing perfection; whenever you ask for extra polish, an agent can refine individual scenes and snap them back into the finished video in seconds.

## Why ExplainerVids?

Most automated video pipelines drive a headless browser frame-by-frame. Microbenchmarks on 1080p vector scenes show that painting a frame takes ~10 ms while PNG screenshot compression and IPC overhead take ~209 ms (~95% wasted), followed by a second full-video re-encode just to composite an overlay bar.

ExplainerVids eliminates those bottlenecks so AI agents can author, inspect, and iterate on explainer videos in minutes instead of an hour:

1. **Native GPU Skia + SkSL shaders (with automatic CPU fallback):** Renders 1920x1080 vector graphics, typography, plots, and real-time SkSL fragment shaders via headless EGL OpenGL (130+ fps single process on a mid-range GPU) and falls back seamlessly to zero-copy multi-core CPU Skia where no GPU is available.
2. **Zero PNG round-trips and zero second-pass re-encoding:** Streams pre-allocated RGBA8888 buffers directly into FFmpeg (`libx264 -preset veryfast`), bakes the proportional top chapter timeline directly into every scene, and joins final scenes via `ffmpeg -f concat -c:v copy` in ~1 second.
3. **Static-frame deduplication + two-layer scene cache:** Unchanged holds skip scene-body redraws. Each scene body is cached losslessly and keyed on what it actually read (its file, imported project and engine modules, data files, its cues and length), so editing one scene or a shared helper redraws only the scenes that use it, and a timing shift elsewhere only re-encodes the 68 px top bar.
4. **Built for AI agents from day one:**
   1. **Cue-synced declarative primitives:** Cards, nodes, progressive arrows with animated data packets, focus rings, code blocks, equations, bar/line/stacked charts, 2D coordinate planes, and SkSL shaders all animate directly against `SCRIPT.md` cue identifiers (`ctx.progress(t, "s01.1")`).
   2. **Sub-second deterministic layout verification:** `explainervids check` measures exact Skia bounding boxes across every cue to catch pairwise overlaps, safe-zone breaches (`y > 945`), and unreadable fonts (`< 30 px`) before rendering video frames.
   3. **Parallel audio + two-pass verification:** Multi-process Kokoro ONNX text-to-speech with SHA1 per-line caching and two-pass `faster-whisper` (`base.en` fast pass with `small.en` fallback) verify every spoken line automatically.
   4. **Drop-in agent instructions:** Ready-to-use skill instructions live in [`SKILL.md`](SKILL.md) right alongside the code.

## Quickstart

Requires Python 3.12 or 3.13, [`uv`](https://docs.astral.sh/uv/), and `ffmpeg` on your `PATH`.

```bash
git clone <repo-url> ExplainerVids
cd ExplainerVids
uv sync

# Check GPU EGL / Skia / FFmpeg status
uv run explainervids info

# Build the included self-explaining demo video (auto-downloads Kokoro ONNX models on first run)
uv run explainervids build demo
```

Outputs are written to `demo/out/`:

1. `explainervids-demo.mp4` (1080p 30 fps H.264 + AAC + embedded chapter markers)
2. `explainervids-demo.vtt` and `explainervids-demo.srt` (word-for-word captions)
3. `explainervids-demo-poster.png` (hero still)

## Creating a New Video

```bash
# 1. Scaffold a clean project
uv run explainervids init my-explainer --title "How Transformers Route Information"

# 2. Edit my-explainer/SCRIPT.md and estimate duration before running TTS
uv run explainervids estimate my-explainer

# 3. Synthesize narration, run listening checks, and lock timeline.json
uv run explainervids tts my-explainer
uv run explainervids verify my-explainer
uv run explainervids timeline my-explainer

# 4. Write scenes in my-explainer/scenes/ (in parallel across subagents if desired)
# 5. Verify layout and inspect sub-second contact sheet before full render
uv run explainervids check my-explainer
uv run explainervids preview my-explainer

# 6. Render and assemble
uv run explainervids render my-explainer
uv run explainervids assemble my-explainer
```

## Included Self-Explaining Demo

The [`demo/`](demo/) directory is a complete 5-chapter (~66-second) animated explainer video designed with minimal text for both technical and non-technical viewers, built entirely by ExplainerVids itself:

1. `S01` (`demo/scenes/s01_bottleneck.py`): Opens with the 80/20 speed-first thesis and uses a proportioned airplane flipbook and camera silhouette to contrast browser screenshots against direct painting onto a 16:9 filmstrip.
2. `S02` (`demo/scenes/s02_engine.py`): 5-step pipeline from script and parallel voice waveforms to a live miniature bar chart, a 16:9 sprocketed filmstrip reusing still frames, and 1-second assembly.
3. `S03` (`demo/scenes/s03_primitives.py`): 2x3 gallery of purposeful building blocks (warping 2D grid with `i`/`j` basis vectors, labeled forecast vs actual curves, ranked speed bars, proportioned airplane with Lift/Weight/Thrust/Drag vectors, readable equations, and a thermal boundary-layer shader around an airfoil).
4. `S04` (`demo/scenes/s04_audio_dedup.py`): Automatic checks showing colliding boxes swept apart above the controls safe line alongside a voice listening check.
5. `S05` (`demo/scenes/s05_summary.py`): Side-by-side breakdown of 80/20 Fast Default (parallel AI agents in minutes) vs Polish on Request (editing one cached 16:9 scene clip in seconds).

## Using with AI Coding Agents

Point your coding agent at [`SKILL.md`](SKILL.md) (or symlink it into your agent's skills directory). It documents the full fast workflow: duration estimation before TTS, background audio synthesis, parallel multi-agent scene authoring, deterministic layout verification, and visual contact-sheet QA.

## Development & Tests

```bash
uv sync --extra dev
uv run pytest -v
```

## License

MIT. See [`LICENSE`](LICENSE).

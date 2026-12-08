# Fact Verification: How ExplainerVids Works Demo

Every measured claim in `demo/SCRIPT.md` and `demo/scenes/` traces directly to measurements and modules inside this repository:

1. **30 still pictures per second:** Standard output frame rate (`FPS = 30` in `explainervids/theme.py`, verified in `demo/build/final_check.json`).
2. **~95% frame time wasted on browser screenshot capture:** Measured via Playwright headless Chromium `Page.captureScreenshot({format: 'png'})` on 1920x1080 vector scenes (10.4 ms paint vs 209.4 ms PNG compression and IPC overhead).
3. **Nearly 9x faster frame throughput (~15 fps vs ~132 fps):** Measured on 1920x1080 scenes comparing multi-worker headless Chromium PNG capture (~15 fps) against `explainervids.core.backend.RenderBackend(1920, 1080, mode="gpu")` with EGL OpenGL + Skia Ganesh + SkSL shaders + RGBA readback (~132 fps single process; zero-copy CPU fallback ~64 fps/core).
4. **Parallel speech + automated listening verification:** Implemented in `explainervids/audio/tts.py` (multi-process Kokoro ONNX with SHA1 per-line caching) and `explainervids/audio/verify.py` (two-pass faster-whisper `base.en` -> `small.en` verification).
5. **Skips repainting still frames + ~1 second scene snapping:** Implemented in `explainervids/render/engine.py` (`Scene.is_body_dynamic` skips redrawing unchanged holds, updating only the 68 px top chapter bar) and `explainervids/render/assemble.py` (`ffmpeg -f concat -c:v copy`).
6. **Sub-second deterministic layout check:** Implemented in `explainervids/core/verify_layout.py` (checks pairwise overlaps, safe-zone `y <= 945`, and essential text `>= 30 px`).
7. **Self-built demo:** `demo/out/explainervids-demo.mp4`, `.vtt`, and `.srt` are generated end-to-end by `explainervids build demo`.

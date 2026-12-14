"""Command-line interface for ExplainerVids."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from explainervids import __version__
from explainervids.audio.models import KOKORO_MODEL_FILE, KOKORO_VOICES_FILE, get_models_dir
from explainervids.audio.timeline import build_timeline, load_timeline
from explainervids.audio.tts import load_project_config, synthesize_project
from explainervids.audio.verify import verify_project
from explainervids.core.backend import probe_backend
from explainervids.core.verify_layout import check_project_layout
from explainervids.render.assemble import assemble_video
from explainervids.render.engine import make_scene_loader, render_project
from explainervids.render.export import export_project
from explainervids.render.preview import render_previews
from explainervids.script import parse_script


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "video"


def _fmt_mmss(sec: float) -> str:
    total = max(0, int(round(sec)))
    m, s = divmod(total, 60)
    return f"{m}:{s:02d}"


def _parse_scenes_arg(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return parts or None


def _ffmpeg_version() -> str:
    try:
        res = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, check=False)
        if res.returncode == 0 and res.stdout:
            return res.stdout.splitlines()[0].strip()
    except OSError:
        pass
    return "not found"


def _cmd_info(_args: argparse.Namespace) -> int:
    probe = probe_backend()
    models_dir = get_models_dir()
    model_ok = (models_dir / KOKORO_MODEL_FILE).is_file()
    voices_ok = (models_dir / KOKORO_VOICES_FILE).is_file()

    print(f"ExplainerVids        : {__version__}")
    print(f"Python        : {sys.version.split()[0]}")
    print(f"Skia          : {probe.get('skia_version', 'unknown')}")
    if probe.get("gpu_available"):
        print(f"GPU Backend   : available ({probe.get('gpu_renderer') or 'EGL'})")
    else:
        print("GPU Backend   : unavailable (CPU raster fallback)")
    print(f"FFmpeg        : {_ffmpeg_version()}")
    print(f"Model Cache   : {models_dir}")
    print(f"  {KOKORO_MODEL_FILE:<18}: {'cached' if model_ok else 'not downloaded'}")
    print(f"  {KOKORO_VOICES_FILE:<18}: {'cached' if voices_ok else 'not downloaded'}")
    return 0


_STARTER_SCENE = '''"""Starter scene S01: clean dark hero title card."""

from __future__ import annotations

import skia

from explainervids.core.easing import ease_out_cubic
from explainervids.core.layout import SAFE_RECT, Rect
from explainervids.core.scene import Scene, SceneContext
from explainervids.theme import HEIGHT, WIDTH, make_font, parse_hex

SCENE_ID = "S01"


def build_scene(ctx: SceneContext) -> Scene:
    scene = Scene(ctx, show_timebar=True)
    scene.mark_cues_active(dur=0.75)

    t_font = make_font(76, kind="sans", weight="bold")
    s_font = make_font(34, kind="sans", weight="regular")
    k_font = make_font(30, kind="mono", weight="semibold")

    @scene.on_draw
    def draw(canvas: skia.Canvas, t: float, bboxes) -> None:
        theme = ctx.theme

        # Subtle radial background gradient.
        bg_paint = skia.Paint(AntiAlias=True)
        bg_paint.setShader(
            skia.GradientShader.MakeRadial(
                center=(WIDTH * 0.5, HEIGHT * 0.45),
                radius=WIDTH * 0.68,
                colors=[parse_hex(theme.bg_center), parse_hex(theme.bg)],
            )
        )
        canvas.drawRect(skia.Rect.MakeWH(WIDTH, HEIGHT), bg_paint)

        p1 = ctx.progress(t, "S01_01", dur=0.65, ease=ease_out_cubic)
        p2 = ctx.progress(t, "S01_02", dur=0.65, ease=ease_out_cubic) if len(ctx.cues) > 1 else p1

        card = SAFE_RECT.inset(120, 150)
        dy1 = (1.0 - p1) * 24.0

        # Card surface.
        card_paint = skia.Paint(Color=parse_hex(theme.surface, 0.92 * p1), AntiAlias=True)
        border_paint = skia.Paint(
            Color=parse_hex(theme.border_hi, 0.75 * p1),
            Style=skia.Paint.kStroke_Style,
            StrokeWidth=2.0,
            AntiAlias=True,
        )
        card_r = card.translate(0.0, dy1)
        canvas.drawRoundRect(card_r.to_skia(), theme.radius, theme.radius, card_paint)
        canvas.drawRoundRect(card_r.to_skia(), theme.radius, theme.radius, border_paint)

        # Kicker label.
        kicker = "EXPLAINER VIDEO"
        kw = k_font.measureText(kicker)
        kx = card_r.cx - kw * 0.5
        ky = card_r.y + 110.0
        canvas.drawString(kicker, kx, ky, k_font, skia.Paint(Color=parse_hex(theme.cyan, p1), AntiAlias=True))

        # Main title.
        title = ctx.timeline.get("title", ctx.title)
        tw = t_font.measureText(title)
        tx = card_r.cx - tw * 0.5
        ty = card_r.y + 230.0
        canvas.drawString(title, tx, ty, t_font, skia.Paint(Color=parse_hex(theme.text, p1), AntiAlias=True))

        # Subtitle appears on cue 2.
        sub = "Script-driven timing, GPU-accelerated vector scenes, instant assembly."
        sw = s_font.measureText(sub)
        sx = card_r.cx - sw * 0.5
        sy = card_r.y + 330.0 + (1.0 - p2) * 16.0
        canvas.drawString(sub, sx, sy, s_font, skia.Paint(Color=parse_hex(theme.text_muted, p2), AntiAlias=True))

        if bboxes is not None:
            bboxes.record("kicker", Rect(kx, ky - 30.0, kw, 36.0), kind="text", font_size=30.0)
            bboxes.record("title", Rect(tx, ty - 76.0, tw, 90.0), kind="text", font_size=76.0)
            if p2 > 0.05:
                bboxes.record("subtitle", Rect(sx, sy - 34.0, sw, 42.0), kind="text", font_size=34.0)

    return scene
'''


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.dir).resolve()
    title = args.title.strip() if args.title else target.name.replace("-", " ").replace("_", " ").title()
    slug = args.slug.strip() if args.slug else _slugify(title)

    if target.exists() and any(target.iterdir()) and not args.force:
        print(f"Error: directory is not empty: {target} (pass --force to overwrite)", file=sys.stderr)
        return 1

    (target / "scenes").mkdir(parents=True, exist_ok=True)

    project_json = {
        "slug": slug,
        "title": title,
        "voice": "af_heart",
        "speed": 1.1,
        "fps": 30,
        "width": 1920,
        "height": 1080,
        "tts_backend": "kokoro",
        "voices": {},
        "pronounce": {},
    }
    (target / "project.json").write_text(json.dumps(project_json, indent=2) + "\n", encoding="utf-8")

    script_md = f"""Title: **{title}**
Voice: af_heart
Speed: 1.1
FPS: 30

---

# Chapter 1. Introduction

## S01 Opening
VISUAL: Centered title card introducing the topic with clean motion.

- `S01_01` NARRATOR: Welcome to {title}, a short visual explainer built from a single script.
- `S01_02` NARRATOR: Every animation locks directly to narration cues so audio and visuals stay in sync.
"""
    (target / "SCRIPT.md").write_text(script_md, encoding="utf-8")

    facts_md = f"""# Verified Facts: {title}

List every quantitative figure, definition, and citation referenced by `SCRIPT.md` before rendering.

1. Video resolution: 1920x1080 at 30 frames per second.
"""
    (target / "FACTS.md").write_text(facts_md, encoding="utf-8")
    (target / "scenes" / "s01_intro.py").write_text(_STARTER_SCENE, encoding="utf-8")

    print(f"Initialized ExplainerVids project in {target}")
    print(f"  Title : {title}")
    print(f"  Slug  : {slug}")
    print(f"  Next  : explainervids build {args.dir}")
    return 0


def _cmd_estimate(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    script = parse_script(root / "SCRIPT.md")
    config = load_project_config(root, script=script)
    timing = config["timing"]
    speed = float(config["speed"])
    eff_wpm = 152.0 * max(0.5, speed)

    total_sec = script.estimate_seconds(
        speed=speed,
        line_gap=timing["line_gap"],
        scene_head=timing["scene_head"],
        scene_tail=timing["scene_tail"],
    )
    print(f"Title    : {config['title']}")
    print(f"Chapters : {len(script.chapters)}   Scenes: {len(script.scenes)}   Speech cues: {len(script.speech_cues)}")
    print(f"Words    : {script.word_count()}   Speed: {speed}x   Estimated runtime: {_fmt_mmss(total_sec)} ({total_sec:.1f}s)")
    print()
    print(f"{'SCENE':<10} {'CH':>3} {'CUES':>5} {'WORDS':>6} {'EST(s)':>8}  TITLE")
    print("-" * 64)
    for sc in script.scenes:
        words = sum(len(re.findall(r"[A-Za-z0-9'-]+", c.text)) for c in sc.cues if c.kind == "speech")
        est = timing["scene_head"] + timing["scene_tail"]
        for i, c in enumerate(sc.cues):
            if c.kind == "hold":
                est += c.hold_sec
            else:
                cw = len(re.findall(r"[A-Za-z0-9'-]+", c.text))
                est += (cw / eff_wpm) * 60.0
                if i + 1 < len(sc.cues) and sc.cues[i + 1].kind == "speech":
                    est += timing["line_gap"]
        print(f"{sc.id:<10} {sc.chapter_index:>3} {len(sc.cues):>5} {words:>6} {est:>8.1f}  {sc.title}")
    return 0


def _cmd_tts(args: argparse.Namespace) -> int:
    res = synthesize_project(
        args.dir,
        workers=args.workers,
        backend=args.backend,
        force=args.force,
    )
    print(
        f"[tts] backend={res['backend']} total={res['total']} "
        f"synthesized={res['synthesized']} cached={res['cached']} ({res['elapsed_s']:.2f}s)"
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    res = verify_project(
        args.dir,
        workers=args.workers,
        max_wer=args.max_wer,
        force=args.force,
        strict=False,
        print_table=True,
    )
    if res["skipped"]:
        print(f"[verify] Skipped ({res['reason']})")
        return 0
    print(
        f"[verify] total={res['total']} cached={res['cached']} "
        f"pass1={res['pass1_count']} pass2={res['pass2_count']} "
        f"failed={len(res['failed'])} ({res['elapsed_s']:.2f}s)"
    )
    return 0 if res["passed"] else 1


def _cmd_timeline(args: argparse.Namespace) -> int:
    tl = build_timeline(args.dir)
    meta = tl.get("_meta", {})
    print(
        f"[timeline] duration={_fmt_mmss(tl['duration'])} ({tl['duration']:.2f}s, {tl['frames']} frames @ {tl['fps']} fps) "
        f"chapters={len(tl['chapters'])} scenes={len(tl['scenes'])} ({meta.get('elapsed_s', 0.0):.2f}s)"
    )
    print(f"  timeline : {meta.get('timeline_path')}")
    print(f"  audio    : {meta.get('narration_path')}")
    print(f"  captions : {meta.get('vtt_path')}, {meta.get('srt_path')}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    tl = load_timeline(root)
    t0 = time.monotonic()
    report = check_project_layout(root, tl, make_scene_loader(root))
    elapsed = time.monotonic() - t0
    print(
        f"[check] ok={report['ok']} moments={report['checked_moments']} "
        f"violations={len(report['violations'])} warnings={len(report['warnings'])} ({elapsed:.2f}s)"
    )
    for v in report["violations"]:
        print(f"  VIOLATION [{v.get('scene_id')} t={v.get('t')}s] {v.get('kind')}: {v}")
    for w in report["warnings"]:
        print(f"  WARNING   [{w.get('scene_id')} t={w.get('t')}s] {w.get('kind')}: {w.get('label')}")
    return 0 if report["ok"] else 1


def _cmd_preview(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    tl = load_timeline(root)
    res = render_previews(
        root,
        tl,
        scene_ids=_parse_scenes_arg(args.scenes),
        make_sheet=not args.no_sheet,
        from_mp4=args.from_mp4,
        all_moments=args.all,
        backend_mode=args.backend,
    )
    print(
        f"[preview] mode={res['mode']} images={res['count']} "
        f"sheet={res['sheet']} ({res['elapsed_s']:.2f}s)"
    )
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    tl = load_timeline(root)
    res = render_project(
        root,
        tl,
        scene_ids=_parse_scenes_arg(args.scenes),
        jobs=args.jobs,
        backend_mode=args.backend,
        preset=args.preset,
        crf=args.crf,
        force=args.force,
    )
    for sc in res["scenes"]:
        if sc["cached"]:
            print(f"  {sc['id']:<10} CACHED  ({sc['frames']} frames)")
        elif sc["bar_only"]:
            print(f"  {sc['id']:<10} BAR   {sc['frames']:>5} frames (body cached, top bar redrawn)  {sc['elapsed_s']:>5.2f}s")
        else:
            print(
                f"  {sc['id']:<10} {sc['backend_used'].upper():<4}  "
                f"{sc['frames']:>5} frames ({sc['dynamic_frames']} dyn / {sc['static_frames']} static)  "
                f"{sc['elapsed_s']:>5.2f}s  {sc['fps']:>6.1f} fps"
            )
    print(
        f"[render] redrawn={res['redrawn_scenes']} bar_only={res['bar_only_scenes']} cached={res['cached_scenes']} "
        f"frames={res['rendered_frames']} dedup={res['dedup_pct']:.1f}% "
        f"effective_fps={res['effective_fps']:.1f} ({res['elapsed_s']:.2f}s)"
    )
    return 0


def _cmd_assemble(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    tl = load_timeline(root)
    res = assemble_video(root, tl, strict_check=True)
    chk = res["check"]
    mb = chk["size_bytes"] / (1024 * 1024)
    print(
        f"[assemble] output={res['output']} ({mb:.2f} MB, {chk['width']}x{chk['height']} "
        f"@ {chk['fps']:.2f} fps, {chk['duration_s']:.2f}s, audio={chk['audio_rms_dbfs']:.1f} dBFS) "
        f"({res['elapsed_s']:.2f}s)"
    )
    print(f"  poster : {res['poster']}")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    root = Path(args.dir).resolve()
    res = export_project(root, load_timeline(root), out_dir=args.out, name=args.name)
    print(f"[export] {res['dir']}: {Path(res['video']).name}, poster.png, {len(res['stills'])} stills")
    for rel in res["stills"]:
        print(f"  {rel}")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    t_total = time.monotonic()
    root = Path(args.dir).resolve()
    timings: list[tuple[str, float, str]] = []

    # 1. TTS
    t0 = time.monotonic()
    tts_res = synthesize_project(
        root,
        workers=args.tts_workers,
        backend=args.tts_backend,
        force=args.force,
    )
    timings.append(
        (
            "tts",
            time.monotonic() - t0,
            f"{tts_res['synthesized']} synth, {tts_res['cached']} cached ({tts_res['backend']})",
        )
    )

    # 2. Verify
    if not args.skip_verify:
        t0 = time.monotonic()
        ver_res = verify_project(
            root,
            workers=args.tts_workers,
            max_wer=args.max_wer,
            force=args.force,
            strict=True,
            print_table=True,
        )
        note = "skipped (silent)" if ver_res["skipped"] else f"{ver_res['total']} ok (P2={ver_res['pass2_count']})"
        timings.append(("verify", time.monotonic() - t0, note))

    # 3. Timeline
    t0 = time.monotonic()
    tl = build_timeline(root)
    timings.append(
        (
            "timeline",
            time.monotonic() - t0,
            f"{_fmt_mmss(tl['duration'])} ({tl['frames']} frames, {len(tl['scenes'])} scenes)",
        )
    )

    # 4. Layout Check
    if not args.skip_check:
        t0 = time.monotonic()
        chk = check_project_layout(root, tl, make_scene_loader(root))
        timings.append(
            (
                "check",
                time.monotonic() - t0,
                f"{chk['checked_moments']} moments, {len(chk['violations'])} violations",
            )
        )
        if not chk["ok"]:
            for v in chk["violations"]:
                print(f"  VIOLATION [{v.get('scene_id')} t={v.get('t')}s] {v.get('kind')}: {v}", file=sys.stderr)
            raise RuntimeError(f"Layout verification failed with {len(chk['violations'])} violation(s)")

    # 5. Render (pre-render preview is available via `explainervids preview`; build outputs final MP4 sheet directly)
    t0 = time.monotonic()
    ren = render_project(
        root,
        tl,
        jobs=args.jobs,
        backend_mode=args.backend,
        preset=args.preset,
        crf=args.crf,
        force=args.force,
    )
    ren_note = (
        f"{ren['redrawn_scenes']} redrawn + {ren['bar_only_scenes']} bar-only of {ren['total_scenes']} scenes, "
        f"{ren['effective_fps']:.1f} fps, {ren['dedup_pct']:.1f}% dedup"
        if ren["rendered_scenes"] > 0
        else f"all {ren['total_scenes']} scenes cached"
    )
    timings.append(("render", time.monotonic() - t0, ren_note))

    # 7. Assemble
    t0 = time.monotonic()
    asm = assemble_video(root, tl, strict_check=True)
    timings.append(("assemble", time.monotonic() - t0, Path(asm["output"]).name))

    # 8. Final MP4 Preview Sheet
    if not args.skip_preview:
        t0 = time.monotonic()
        fprev = render_previews(root, tl, make_sheet=True, from_mp4=True)
        timings.append(("mp4-sheet", time.monotonic() - t0, f"{fprev['count']} stills"))

    total_s = time.monotonic() - t_total

    print()
    print("ExplainerVids Build Summary")
    print("=" * 68)
    print(f"{'STAGE':<12} {'TIME':>8}  NOTES")
    print("-" * 68)
    for stage, dur_s, note in timings:
        print(f"{stage:<12} {dur_s:>7.2f}s  {note}")
    print("-" * 68)
    print(
        f"{'TOTAL':<12} {total_s:>7.2f}s  "
        f"render_fps={ren['effective_fps']:.1f}  dedup={ren['dedup_pct']:.1f}%"
    )
    print(f"Output : {asm['output']}")
    print(f"Poster : {asm['poster']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="explainervids",
        description="Fast GPU-accelerated Skia + SkSL explainer video engine.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="Show environment, GPU backend, FFmpeg, and model cache info")
    p_info.set_defaults(func=_cmd_info)

    p_init = sub.add_parser("init", help="Create a starter ExplainerVids project directory")
    p_init.add_argument("dir", help="Target project directory")
    p_init.add_argument("--title", default=None, help="Video title")
    p_init.add_argument("--slug", default=None, help="Output file slug")
    p_init.add_argument("--force", action="store_true", help="Allow initializing into a non-empty directory")
    p_init.set_defaults(func=_cmd_init)

    p_est = sub.add_parser("estimate", help="Estimate runtime from SCRIPT.md word count")
    p_est.add_argument("dir", help="Project directory")
    p_est.set_defaults(func=_cmd_estimate)

    p_tts = sub.add_parser("tts", help="Synthesize speech cues in parallel with SHA1 caching")
    p_tts.add_argument("dir", help="Project directory")
    p_tts.add_argument("--workers", type=int, default=None, help="Parallel TTS worker count")
    p_tts.add_argument("--backend", choices=("kokoro", "silent"), default=None, help="TTS backend override")
    p_tts.add_argument("--force", action="store_true", help="Re-synthesize all lines ignoring cache")
    p_tts.set_defaults(func=_cmd_tts)

    p_ver = sub.add_parser("verify", help="Verify synthesized TTS lines with two-pass faster-whisper")
    p_ver.add_argument("dir", help="Project directory")
    p_ver.add_argument("--workers", type=int, default=None, help="Parallel pass-1 worker count")
    p_ver.add_argument("--max-wer", type=float, default=0.08, help="Maximum allowed word error rate")
    p_ver.add_argument("--force", action="store_true", help="Re-verify all lines ignoring cache")
    p_ver.set_defaults(func=_cmd_verify)

    p_tl = sub.add_parser("timeline", help="Build timeline.json, narration.wav, captions, and chapters")
    p_tl.add_argument("dir", help="Project directory")
    p_tl.set_defaults(func=_cmd_timeline)

    p_chk = sub.add_parser("check", help="Run automated bounding-box overlap and safe-zone layout checks")
    p_chk.add_argument("dir", help="Project directory")
    p_chk.set_defaults(func=_cmd_check)

    p_prev = sub.add_parser("preview", help="Render sub-second keyframe stills and a contact sheet")
    p_prev.add_argument("dir", help="Project directory")
    p_prev.add_argument("--scenes", "--scene", dest="scenes", default=None, help="Comma-separated scene IDs (e.g. S01,S02)")
    p_prev.add_argument("--all", action="store_true", help="Render every cue moment instead of 1 hero frame per scene")
    p_prev.add_argument("--no-sheet", action="store_true", help="Skip stitching the contact sheet")
    p_prev.add_argument("--from-mp4", action="store_true", help="Extract inspection stills from final out/<slug>.mp4")
    p_prev.add_argument("--backend", choices=("auto", "gpu", "cpu"), default="auto", help="Render backend")
    p_prev.set_defaults(func=_cmd_preview)

    p_ren = sub.add_parser("render", help="Render stale scenes to MP4 in parallel")
    p_ren.add_argument("dir", help="Project directory")
    p_ren.add_argument("--scenes", default=None, help="Comma-separated scene IDs (e.g. S01,S02)")
    p_ren.add_argument("--jobs", "-j", type=int, default=None, help="Parallel render workers")
    p_ren.add_argument("--backend", choices=("auto", "gpu", "cpu"), default="auto", help="Render backend")
    p_ren.add_argument("--preset", default=None, help="x264 preset (default: veryfast)")
    p_ren.add_argument("--crf", type=int, default=None, help="x264 CRF quality (default: 17)")
    p_ren.add_argument("--force", action="store_true", help="Re-render even if content hash matches")
    p_ren.set_defaults(func=_cmd_render)

    p_asm = sub.add_parser("assemble", help="Concat scene MP4s (-c:v copy), mux audio + chapters, and check")
    p_asm.add_argument("dir", help="Project directory")
    p_asm.set_defaults(func=_cmd_assemble)

    p_exp = sub.add_parser("export", help="Write a publish folder: video, captions, poster, and named stills")
    p_exp.add_argument("dir", help="Project directory")
    p_exp.add_argument("--out", default=None, help="Output folder (default: project.json export.dir or out/export)")
    p_exp.add_argument("--name", default=None, help="Video and caption file name (default: export.name or slug)")
    p_exp.set_defaults(func=_cmd_export)

    p_bld = sub.add_parser("build", help="Run full ExplainerVids pipeline end-to-end")
    p_bld.add_argument("dir", help="Project directory")
    p_bld.add_argument("--jobs", "-j", type=int, default=None, help="Parallel render workers")
    p_bld.add_argument("--tts-workers", type=int, default=None, help="Parallel TTS/verify workers")
    p_bld.add_argument("--backend", choices=("auto", "gpu", "cpu"), default="auto", help="Render backend")
    p_bld.add_argument("--tts-backend", choices=("kokoro", "silent"), default=None, help="TTS backend override")
    p_bld.add_argument("--preset", default=None, help="x264 preset (default: veryfast)")
    p_bld.add_argument("--crf", type=int, default=None, help="x264 CRF quality (default: 17)")
    p_bld.add_argument("--max-wer", type=float, default=0.08, help="Max WER for verification")
    p_bld.add_argument("--skip-verify", action="store_true", help="Skip Whisper verification")
    p_bld.add_argument("--skip-check", action="store_true", help="Skip automated layout check")
    p_bld.add_argument("--skip-preview", action="store_true", help="Skip preview contact sheets")
    p_bld.add_argument("--force", action="store_true", help="Ignore caches for TTS, verify, and render")
    p_bld.set_defaults(func=_cmd_build)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

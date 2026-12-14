"""Parallel per-scene video render engine with content hashing and static-frame deduplication."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import multiprocessing
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from types import ModuleType
from typing import Any

import skia

from explainervids.audio.tts import load_project_config
from explainervids.core.backend import BackendMode, RenderBackend
from explainervids.core.scene import Scene, SceneContext
from explainervids.core.timebar import draw_timebar
from explainervids.theme import DEFAULT_THEME, FPS, HEIGHT, TIMEBAR_H, WIDTH, Theme

_PKG_DIR = Path(__file__).resolve().parent.parent


def _extract_scene_id_from_ast(path: Path) -> str | None:
    """Safely extract a top-level `SCENE_ID = "..."` string literal via AST without importing."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SCENE_ID":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "SCENE_ID":
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    return node.value.value
    return None


def find_scene_file(project_dir: str | Path, scene_id: str) -> Path:
    """Locate the scene module file for `scene_id` under `<project>/scenes/`."""
    root = Path(project_dir).resolve()
    scenes_dir = root / "scenes"
    if not scenes_dir.is_dir():
        raise FileNotFoundError(f"Scenes directory not found: {scenes_dir}")

    sid_low = scene_id.lower()
    py_files = sorted(
        p for p in scenes_dir.glob("*.py") if not p.name.startswith("_") and p.name != "__init__.py"
    )

    # 1. Exact stem match (case-insensitive): S01.py / s01.py
    for p in py_files:
        if p.stem.lower() == sid_low:
            return p

    # 2. Prefix match (case-insensitive): s01_intro.py / S01-intro.py
    for p in py_files:
        stem_low = p.stem.lower()
        if stem_low.startswith(sid_low + "_") or stem_low.startswith(sid_low + "-"):
            return p

    # 3. Explicit SCENE_ID attribute match
    for p in py_files:
        declared = _extract_scene_id_from_ast(p)
        if declared and declared.lower() == sid_low:
            return p

    avail = ", ".join(p.name for p in py_files) or "(none)"
    raise FileNotFoundError(
        f"No scene module found for {scene_id!r} in {scenes_dir} (available: {avail})"
    )


def load_scene_module(project_dir: str | Path, scene_id: str) -> ModuleType:
    """Dynamically import a scene module from `<project>/scenes/`."""
    root = Path(project_dir).resolve()
    scene_file = find_scene_file(root, scene_id)

    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)

    mod_name = f"explainervids_scene_{hashlib.sha1(str(scene_file).encode('utf-8')).hexdigest()[:12]}_{scene_file.stem}"
    spec = importlib.util.spec_from_file_location(mod_name, scene_file)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not create module spec for {scene_file}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)

    if not callable(getattr(module, "build_scene", None)):
        raise AttributeError(
            f"Scene module {scene_file} must define a callable `build_scene(ctx: SceneContext) -> Scene`"
        )
    return module


def build_scene_instance(
    project_dir: str | Path,
    scene_data: dict[str, Any],
    timeline: dict[str, Any],
    theme: Theme = DEFAULT_THEME,
) -> Scene:
    """Load and instantiate a Scene object for `scene_data`."""
    sid = str(scene_data["id"])
    mod = load_scene_module(project_dir, sid)
    ctx = SceneContext(sid, scene_data, timeline, theme=theme)
    scene = mod.build_scene(ctx)
    if not isinstance(scene, Scene):
        raise TypeError(f"{sid}: build_scene(ctx) returned {type(scene).__name__}, expected Scene")
    return scene


def make_scene_loader(project_dir: str | Path):
    """Return a `scene_loader(scene_id, ctx) -> Scene` callback for `check_project_layout`."""
    root = Path(project_dir).resolve()

    def _loader(scene_id: str, ctx: SceneContext) -> Scene:
        mod = load_scene_module(root, scene_id)
        scene = mod.build_scene(ctx)
        if not isinstance(scene, Scene):
            raise TypeError(
                f"{scene_id}: build_scene(ctx) returned {type(scene).__name__}, expected Scene"
            )
        return scene

    return _loader


def _hash_engine_sources() -> str:
    """Hash theme, core, and primitives Python sources so engine edits invalidate scenes cleanly."""
    h = hashlib.sha256()
    candidates: list[Path] = []
    theme_py = _PKG_DIR / "theme.py"
    if theme_py.is_file():
        candidates.append(theme_py)
    for sub in ("core", "primitives"):
        d = _PKG_DIR / sub
        if d.is_dir():
            candidates.extend(sorted(d.rglob("*.py")))
    for p in candidates:
        rel = str(p.relative_to(_PKG_DIR)).encode("utf-8")
        h.update(rel)
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def compute_scene_hash(
    project_dir: str | Path,
    scene_data: dict[str, Any],
    timeline: dict[str, Any],
    preset: str,
    crf: int,
    engine_hash: str | None = None,
) -> str:
    """Compute a content hash that invalidates ONLY when this scene's inputs change."""
    root = Path(project_dir).resolve()
    sid = str(scene_data["id"])
    scene_file = find_scene_file(root, sid)

    h = hashlib.sha256()
    h.update(b"explainervids-scene-hash-v1\0")
    h.update((engine_hash or _hash_engine_sources()).encode("utf-8"))
    h.update(b"\0")

    # Scene source file itself.
    h.update(scene_file.name.encode("utf-8"))
    h.update(b"\0")
    h.update(scene_file.read_bytes())
    h.update(b"\0")

    # Optional project-local shared helper modules under scenes/_*.py.
    scenes_dir = root / "scenes"
    for helper in sorted(scenes_dir.glob("_*.py")):
        if helper.name == "__init__.py":
            continue
        h.update(helper.name.encode("utf-8"))
        h.update(b"\0")
        h.update(helper.read_bytes())
        h.update(b"\0")

    # Only this scene's timeline slice + global chapters/duration (for the top timebar) + encode config.
    meta_payload = {
        "scene_data": scene_data,
        "chapters": timeline.get("chapters", []),
        "stops": timeline.get("stops", []),
        "duration": timeline.get("duration", 0.0),
        "width": int(timeline.get("width", WIDTH)),
        "height": int(timeline.get("height", HEIGHT)),
        "fps": int(timeline.get("fps", FPS)),
        "preset": preset,
        "crf": int(crf),
    }
    h.update(json.dumps(meta_payload, sort_keys=True, ensure_ascii=True).encode("utf-8"))
    return h.hexdigest()


def _render_scene_job(job: dict[str, Any]) -> dict[str, Any]:
    """Worker entrypoint: render a single scene to MP4 via Skia -> ffmpeg pipe."""
    t0 = time.monotonic()
    project_dir = Path(job["project_dir"])
    scene_id = str(job["scene_id"])
    timeline = json.loads(Path(job["timeline_path"]).read_text(encoding="utf-8"))
    scene_data = next(s for s in timeline["scenes"] if str(s["id"]) == scene_id)

    width = int(job["width"])
    height = int(job["height"])
    fps = int(job["fps"])
    preset = str(job["preset"])
    crf = int(job["crf"])
    backend_mode: BackendMode = job["backend_mode"]

    out_mp4 = Path(job["out_mp4"])
    hash_path = Path(job["hash_path"])
    scene_hash = str(job["scene_hash"])
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_mp4 = out_mp4.with_name(f".{out_mp4.stem}.{os.getpid()}.tmp.mp4")

    scene = build_scene_instance(project_dir, scene_data, timeline, theme=DEFAULT_THEME)
    n_frames = int(scene_data["frames"])
    scene_start = float(scene_data["start"])
    show_timebar = bool(getattr(scene, "show_timebar", True))
    dt = 1.0 / float(fps)

    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-movflags",
        "+faststart",
        str(tmp_mp4),
    ]

    backend = RenderBackend(width=width, height=height, mode=backend_mode)
    backend_used = backend.active_mode
    gpu_renderer = backend.gpu_renderer
    proc: subprocess.Popen[bytes] | None = None

    dynamic_frames = 0
    static_frames = 0

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        stdin = proc.stdin
        canvas = backend.canvas
        timebar_clip = skia.Rect.MakeXYWH(0.0, 0.0, float(width), float(TIMEBAR_H))

        last_drawn = False
        frame_mv: memoryview | None = None

        for f in range(n_frames):
            t = f * dt
            global_t = scene_start + t

            if (not last_drawn) or scene.is_dynamic(t):
                scene.draw(canvas, t, None)
                frame_mv = backend.rgba_bytes()
                stdin.write(frame_mv)
                last_drawn = True
                dynamic_frames += 1
            else:
                static_frames += 1
                if show_timebar:
                    canvas.save()
                    canvas.clipRect(timebar_clip)
                    draw_timebar(canvas, timeline, global_t, theme=DEFAULT_THEME)
                    canvas.restore()
                    frame_mv = backend.rgba_bytes()
                    stdin.write(frame_mv)
                else:
                    assert frame_mv is not None
                    stdin.write(frame_mv)

        stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr is not None else b""
        rc = proc.wait()
        if rc != 0:
            err_msg = stderr_bytes.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg failed for scene {scene_id} (rc={rc}): {err_msg}")

        tmp_mp4.replace(out_mp4)
        hash_path.write_text(scene_hash + "\n", encoding="utf-8")
    except Exception:
        if proc is not None and proc.poll() is None:
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except OSError:
                pass
            proc.kill()
            proc.wait()
        try:
            tmp_mp4.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        backend.close()

    elapsed = time.monotonic() - t0
    return {
        "id": scene_id,
        "frames": n_frames,
        "dynamic_frames": dynamic_frames,
        "static_frames": static_frames,
        "elapsed_s": round(elapsed, 3),
        "fps": round(n_frames / max(elapsed, 1e-6), 1),
        "backend_used": backend_used,
        "gpu_renderer": gpu_renderer,
        "cached": False,
        "output": str(out_mp4),
    }


def render_project(
    project_dir: str | Path,
    timeline: dict[str, Any],
    scene_ids: list[str] | None = None,
    jobs: int | None = None,
    backend_mode: BackendMode = "auto",
    preset: str | None = None,
    crf: int | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Render all stale scenes in parallel to build/video/<scene_id>.mp4."""
    t0 = time.monotonic()
    root = Path(project_dir).resolve()
    config = load_project_config(root)

    eff_preset = preset or str(config["video"]["preset"])
    eff_crf = int(config["video"]["crf"] if crf is None else crf)
    width = int(timeline.get("width", config["width"]))
    height = int(timeline.get("height", config["height"]))
    fps = int(timeline.get("fps", config["fps"]))

    timeline_path = root / "build" / "timeline.json"
    if not timeline_path.is_file():
        timeline_path.parent.mkdir(parents=True, exist_ok=True)
        timeline_path.write_text(json.dumps(timeline, indent=2) + "\n", encoding="utf-8")

    video_dir = root / "build" / "video"
    video_dir.mkdir(parents=True, exist_ok=True)

    wanted = {s.lower() for s in scene_ids} if scene_ids else None
    scenes = [
        s for s in timeline.get("scenes", []) if wanted is None or str(s["id"]).lower() in wanted
    ]
    if not scenes:
        raise ValueError("No matching scenes found to render")

    engine_hash = _hash_engine_sources()
    results_by_id: dict[str, dict[str, Any]] = {}
    stale_jobs: list[dict[str, Any]] = []

    for s in scenes:
        sid = str(s["id"])
        out_mp4 = video_dir / f"{sid}.mp4"
        hash_path = video_dir / f"{sid}.hash"
        sc_hash = compute_scene_hash(
            root,
            s,
            timeline,
            preset=eff_preset,
            crf=eff_crf,
            engine_hash=engine_hash,
        )

        is_fresh = (
            not force
            and out_mp4.is_file()
            and out_mp4.stat().st_size > 0
            and hash_path.is_file()
            and hash_path.read_text(encoding="utf-8").strip() == sc_hash
        )
        if is_fresh:
            results_by_id[sid] = {
                "id": sid,
                "frames": int(s["frames"]),
                "dynamic_frames": 0,
                "static_frames": 0,
                "elapsed_s": 0.0,
                "fps": 0.0,
                "backend_used": "cached",
                "gpu_renderer": None,
                "cached": True,
                "output": str(out_mp4),
            }
        else:
            stale_jobs.append(
                {
                    "project_dir": str(root),
                    "scene_id": sid,
                    "timeline_path": str(timeline_path),
                    "out_mp4": str(out_mp4),
                    "hash_path": str(hash_path),
                    "scene_hash": sc_hash,
                    "backend_mode": backend_mode,
                    "preset": eff_preset,
                    "crf": eff_crf,
                    "width": width,
                    "height": height,
                    "fps": fps,
                }
            )

    if stale_jobs:
        default_jobs = min(os.cpu_count() or 4, 6)
        n_workers = max(1, min(jobs or default_jobs, len(stale_jobs)))
        if n_workers == 1:
            for job in stale_jobs:
                res = _render_scene_job(job)
                results_by_id[res["id"]] = res
        else:
            ctx = multiprocessing.get_context("spawn")
            with ProcessPoolExecutor(max_workers=n_workers, mp_context=ctx) as pool:
                futs = {pool.submit(_render_scene_job, job): job["scene_id"] for job in stale_jobs}
                for fut in as_completed(futs):
                    res = fut.result()
                    results_by_id[res["id"]] = res

    ordered = [results_by_id[str(s["id"])] for s in scenes]
    elapsed = time.monotonic() - t0

    total_frames = sum(r["frames"] for r in ordered)
    rendered = [r for r in ordered if not r["cached"]]
    rendered_frames = sum(r["frames"] for r in rendered)
    dynamic_frames = sum(r["dynamic_frames"] for r in rendered)
    static_frames = sum(r["static_frames"] for r in rendered)
    dedup_pct = (100.0 * static_frames / rendered_frames) if rendered_frames > 0 else 0.0
    effective_fps = (rendered_frames / max(elapsed, 1e-6)) if rendered_frames > 0 else 0.0

    return {
        "scenes": ordered,
        "total_scenes": len(ordered),
        "rendered_scenes": len(rendered),
        "cached_scenes": len(ordered) - len(rendered),
        "total_frames": total_frames,
        "rendered_frames": rendered_frames,
        "dynamic_frames": dynamic_frames,
        "static_frames": static_frames,
        "dedup_pct": round(dedup_pct, 1),
        "elapsed_s": round(elapsed, 3),
        "effective_fps": round(effective_fps, 1),
        "preset": eff_preset,
        "crf": eff_crf,
    }

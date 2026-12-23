"""Parallel per-scene video render engine with a two-layer scene cache and static-frame deduplication."""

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
from dataclasses import asdict
from pathlib import Path
from types import ModuleType
from typing import Any

import skia

from explainervids.audio.tts import load_project_config
from explainervids.core.backend import BackendMode, RenderBackend
from explainervids.core.scene import Scene, SceneContext
from explainervids.core.timebar import draw_timebar, timebar_state
from explainervids.core import deps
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


# Bump when the body or final encoding changes in a way that must invalidate every cached scene.
CACHE_VERSION = "explainervids-cache-v3"
_BODY_DIR = "body"
_FFMPEG_COLOR = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]


def _sha_json(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=True, default=str).encode("utf-8")).hexdigest()


def _hash_bar_sources() -> str:
    """Hash the code that draws the top bar, so bar edits recomposite scenes without redrawing their bodies."""
    h = hashlib.sha256()
    for rel in ("core/timebar.py", "theme.py"):
        h.update((_PKG_DIR / rel).read_bytes())
    return h.hexdigest()


def scene_body_key(project_dir: str | Path, scene_data: dict[str, Any], timeline: dict[str, Any]) -> str:
    """Key for a scene's body from inputs known before rendering: its file, its cues and length (scene-relative),
    and the video's chapter and stop structure. Absolute start times are left out, so a scene whose start
    moves keeps its body. Modules and data files the scene reads are added from its manifest after rendering."""
    scene_file = find_scene_file(project_dir, str(scene_data["id"]))
    cues = [{k: v for k, v in c.items() if k not in ("start", "end", "wav", "caption")} for c in scene_data.get("cues", [])]
    payload = {
        "version": CACHE_VERSION,
        "skia": getattr(skia, "__version__", ""),
        "scene_file": scene_file.name,
        "scene_src": hashlib.sha256(scene_file.read_bytes()).hexdigest(),
        "scene": {k: v for k, v in scene_data.items() if k not in ("start", "end", "cues")},
        "cues": cues,
        "chapters": [[c.get("index"), c.get("title"), c.get("number")] for c in timeline.get("chapters", [])],
        "stops": [
            [s.get("index"), s.get("title"), s.get("chapter_index"), s.get("scene_ids")] for s in timeline.get("stops", [])
        ],
        "size": [int(timeline.get("width", WIDTH)), int(timeline.get("height", HEIGHT)), int(timeline.get("fps", FPS))],
    }
    return _sha_json(payload)


def _body_hash(manifest: dict[str, Any]) -> str:
    return _sha_json({"key": manifest["key"], "deps": manifest["deps"]})


def _final_key(
    body_hash: str,
    bar: dict[str, Any],
    scene_data: dict[str, Any],
    timeline: dict[str, Any],
    preset: str,
    crf: int,
    bar_src: str,
) -> str:
    timing = None
    if bar.get("show"):
        timing = {
            "start": scene_data["start"],
            "duration": timeline.get("duration", 0.0),
            "chapters": timeline.get("chapters", []),
            "stops": timeline.get("stops", []),
            "bar_src": bar_src,
        }
    return _sha_json(
        {
            "version": CACHE_VERSION,
            "body": body_hash,
            "bar": bar,
            "timing": timing,
            "frames": int(scene_data["frames"]),
            "preset": preset,
            "crf": int(crf),
        }
    )


def compute_scene_hash(
    project_dir: str | Path,
    scene_data: dict[str, Any],
    timeline: dict[str, Any],
    preset: str,
    crf: int,
) -> str | None:
    """Final-video key for a scene from its last body manifest, or None when the body itself is stale."""
    root = Path(project_dir).resolve()
    video_dir = root / "build" / "video"
    manifest = _fresh_body_manifest(root, scene_data, timeline, deps.FileHasher(video_dir / ".dephash.json"))
    if manifest is None:
        return None
    return _final_key(_body_hash(manifest), manifest["bar"], scene_data, timeline, preset, crf, _hash_bar_sources())


def _fresh_body_manifest(
    root: Path, scene_data: dict[str, Any], timeline: dict[str, Any], hasher: deps.FileHasher
) -> dict[str, Any] | None:
    sid = str(scene_data["id"])
    body_dir = root / "build" / "video" / _BODY_DIR
    man_path = body_dir / f"{sid}.json"
    body = body_dir / f"{sid}.mkv"
    if not (man_path.is_file() and body.is_file() and body.stat().st_size > 0):
        return None
    try:
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if manifest.get("key") != scene_body_key(root, scene_data, timeline):
        return None
    if int(manifest.get("frames", -1)) != int(scene_data["frames"]):
        return None
    for path, digest in manifest.get("deps", {}).items():
        if hasher.sha(path) != digest:
            return None
    return manifest


def _x264_out(preset: str, crf: int, out: Path) -> list[str]:
    return [
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
        *_FFMPEG_COLOR, "-movflags", "+faststart", str(out),
    ]  # fmt: skip


def _run_ffmpeg_pipe(cmd: list[str], frames: Any, label: str) -> None:
    """Feed byte frames from `frames` to an ffmpeg process on stdin; raise with its stderr on failure."""
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for buf in frames:
            proc.stdin.write(buf)
        proc.stdin.close()
    except BaseException:
        try:
            proc.stdin.close()
        except OSError:
            pass
        proc.kill()
        proc.wait()
        raise
    err = proc.stderr.read() if proc.stderr is not None else b""
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed for {label}: {err.decode('utf-8', errors='replace').strip()}")


def _render_body(job: dict[str, Any], timeline: dict[str, Any], scene_data: dict[str, Any]) -> dict[str, Any]:
    """Draw the scene body (no top bar) to a lossless video and record every file it read."""
    project_dir = Path(job["project_dir"])
    scene_id = str(job["scene_id"])
    width, height, fps = int(job["width"]), int(job["height"]), int(job["fps"])
    body_path = Path(job["body_path"])
    body_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = body_path.with_name(f".{body_path.stem}.{os.getpid()}.tmp.mkv")

    deps.purge_project_modules(project_dir)
    deps.begin()
    try:
        scene = build_scene_instance(project_dir, scene_data, timeline, theme=DEFAULT_THEME)
        n_frames = int(scene_data["frames"])
        dt = 1.0 / float(fps)
        backend = RenderBackend(width=width, height=height, mode=job["backend_mode"])
        counts = {"dynamic": 0, "static": 0}

        def frames():
            last: bytes | memoryview | None = None
            for f in range(n_frames):
                t = f * dt
                if last is None or scene.is_dynamic(t):
                    scene.render(backend.canvas, t, None)
                    last = backend.rgba_bytes()
                    counts["dynamic"] += 1
                else:
                    counts["static"] += 1
                yield last

        cmd = [
            "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{height}",
            "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-pix_fmt", "yuv420p",
            *_FFMPEG_COLOR, str(tmp),
        ]  # fmt: skip
        try:
            _run_ffmpeg_pipe(cmd, frames(), f"scene {scene_id} body")
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            backend.close()
        backend_used, gpu_renderer = backend.active_mode, backend.gpu_renderer
    finally:
        dep_files = deps.end(project_dir)

    tmp.replace(body_path)
    hasher = deps.FileHasher()
    manifest = {
        "key": job["body_key"],
        "frames": int(scene_data["frames"]),
        "deps": {p: hasher.sha(p) for p in dep_files},
        "bar": {"show": bool(getattr(scene, "show_timebar", True)), "theme": asdict(scene.ctx.theme)},
    }
    Path(job["manifest_path"]).write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return {
        "manifest": manifest,
        "dynamic_frames": counts["dynamic"],
        "static_frames": counts["static"],
        "backend_used": backend_used,
        "gpu_renderer": gpu_renderer,
    }


def _composite(job: dict[str, Any], timeline: dict[str, Any], scene_data: dict[str, Any], bar: dict[str, Any]) -> None:
    """Encode the final scene video: the lossless body with the top bar drawn for this scene's place in the video."""
    width, fps = int(job["width"]), int(job["fps"])
    n_frames = int(scene_data["frames"])
    out_mp4 = Path(job["out_mp4"])
    tmp = out_mp4.with_name(f".{out_mp4.stem}.{os.getpid()}.tmp.mp4")
    base = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(job["body_path"])]
    encode = _x264_out(str(job["preset"]), int(job["crf"]), tmp)
    try:
        if not bar.get("show", True):
            res = subprocess.run([*base, "-frames:v", str(n_frames), *encode], capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"ffmpeg failed for scene {job['scene_id']}: {res.stderr.strip()}")
        else:
            theme = Theme(**bar["theme"]) if bar.get("theme") else DEFAULT_THEME
            strip = RenderBackend(width=width, height=TIMEBAR_H, mode="cpu")
            start = float(scene_data["start"])

            def strips():
                last_state, buf = None, b""
                for f in range(n_frames):
                    gt = start + f / float(fps)
                    state = timebar_state(timeline, gt)
                    if state != last_state:
                        draw_timebar(strip.canvas, timeline, gt, theme=theme)
                        buf, last_state = bytes(strip.rgba_bytes()), state
                    yield buf

            # Matroska rounds times to 1 ms; count frames instead, or the overlay drops the last one when it rounds up
            exact = f"settb=1/{fps},setpts=N"
            cmd = [
                *base, "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{width}x{TIMEBAR_H}", "-r", str(fps), "-i", "-",
                "-filter_complex", f"[0:v]{exact}[body];[1:v]{exact}[bar];[body][bar]overlay=0:0:eof_action=endall:format=yuv420[v]", "-map", "[v]",
                "-frames:v", str(n_frames), *encode,
            ]  # fmt: skip
            try:
                _run_ffmpeg_pipe(cmd, strips(), f"scene {job['scene_id']} top bar")
            finally:
                strip.close()
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out_mp4)


def _render_scene_job(job: dict[str, Any]) -> dict[str, Any]:
    """Worker entrypoint: (re)draw the scene body when its inputs changed, then encode the final scene video."""
    t0 = time.monotonic()
    timeline = json.loads(Path(job["timeline_path"]).read_text(encoding="utf-8"))
    scene_data = next(s for s in timeline["scenes"] if str(s["id"]) == str(job["scene_id"]))
    info: dict[str, Any] = {"dynamic_frames": 0, "static_frames": 0, "backend_used": "bar", "gpu_renderer": None}
    if job["manifest"] is None:
        info = _render_body(job, timeline, scene_data)
        manifest = info.pop("manifest")
    else:
        manifest = job["manifest"]
    final_key = _final_key(
        _body_hash(manifest), manifest["bar"], scene_data, timeline, str(job["preset"]), int(job["crf"]), job["bar_src"]
    )
    _composite(job, timeline, scene_data, manifest["bar"])
    Path(job["hash_path"]).write_text(final_key + "\n", encoding="utf-8")
    elapsed = time.monotonic() - t0
    n_frames = int(scene_data["frames"])
    return {
        "id": str(job["scene_id"]),
        "frames": n_frames,
        "elapsed_s": round(elapsed, 3),
        "fps": round(n_frames / max(elapsed, 1e-6), 1),
        "cached": False,
        "bar_only": job["manifest"] is not None,
        "output": str(job["out_mp4"]),
        **info,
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
    """Render stale scenes in parallel to build/video/<scene_id>.mp4.

    Each scene is cached in two layers. The body (everything but the top bar) is a lossless video in
    build/video/body/, redrawn only when the scene's own inputs change: its file, the modules and data files
    it read last time, its cues and length. The final scene video adds the top bar for the scene's place in
    the whole video, so a timing change elsewhere only re-encodes it from the cached body.
    """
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
    body_dir = video_dir / _BODY_DIR
    body_dir.mkdir(parents=True, exist_ok=True)

    wanted = {s.lower() for s in scene_ids} if scene_ids else None
    scenes = [
        s for s in timeline.get("scenes", []) if wanted is None or str(s["id"]).lower() in wanted
    ]
    if not scenes:
        raise ValueError("No matching scenes found to render")

    hasher = deps.FileHasher(video_dir / ".dephash.json")
    bar_src = _hash_bar_sources()
    results_by_id: dict[str, dict[str, Any]] = {}
    stale_jobs: list[dict[str, Any]] = []

    for s in scenes:
        sid = str(s["id"])
        out_mp4 = video_dir / f"{sid}.mp4"
        hash_path = video_dir / f"{sid}.hash"
        manifest = None if force else _fresh_body_manifest(root, s, timeline, hasher)
        final_key = (
            _final_key(_body_hash(manifest), manifest["bar"], s, timeline, eff_preset, eff_crf, bar_src)
            if manifest is not None
            else None
        )
        is_fresh = (
            final_key is not None
            and out_mp4.is_file()
            and out_mp4.stat().st_size > 0
            and hash_path.is_file()
            and hash_path.read_text(encoding="utf-8").strip() == final_key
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
                "bar_only": False,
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
                    "body_path": str(body_dir / f"{sid}.mkv"),
                    "manifest_path": str(body_dir / f"{sid}.json"),
                    "body_key": scene_body_key(root, s, timeline),
                    "manifest": manifest,
                    "bar_src": bar_src,
                    "backend_mode": backend_mode,
                    "preset": eff_preset,
                    "crf": eff_crf,
                    "width": width,
                    "height": height,
                    "fps": fps,
                }
            )
    hasher.save()

    if stale_jobs:
        # Body redraws first: they are the slow jobs, so the pool stays busy with top-bar recomposites at the end.
        stale_jobs.sort(key=lambda j: (j["manifest"] is not None, -_frames_of(timeline, j["scene_id"])))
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
    redrawn = [r for r in rendered if not r["bar_only"]]
    rendered_frames = sum(r["frames"] for r in rendered)
    dynamic_frames = sum(r["dynamic_frames"] for r in redrawn)
    static_frames = sum(r["static_frames"] for r in redrawn)
    redrawn_frames = sum(r["frames"] for r in redrawn)
    dedup_pct = (100.0 * static_frames / redrawn_frames) if redrawn_frames > 0 else 0.0
    effective_fps = (rendered_frames / max(elapsed, 1e-6)) if rendered_frames > 0 else 0.0

    return {
        "scenes": ordered,
        "total_scenes": len(ordered),
        "rendered_scenes": len(rendered),
        "redrawn_scenes": len(redrawn),
        "bar_only_scenes": len(rendered) - len(redrawn),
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


def _frames_of(timeline: dict[str, Any], scene_id: str) -> int:
    return next((int(s["frames"]) for s in timeline.get("scenes", []) if str(s["id"]) == scene_id), 0)

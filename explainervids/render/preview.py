"""Sub-second direct keyframe previewer and final MP4 visual inspection contact sheets."""

from __future__ import annotations

import math
import subprocess
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from explainervids.core.backend import BackendMode, RenderBackend
from explainervids.render.engine import build_scene_instance
from explainervids.theme import DEFAULT_THEME, HEIGHT, WIDTH


def _load_label_font(size: int = 18) -> ImageFont.ImageFont:
    candidates = (
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    )
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                pass
    return ImageFont.load_default()


def _build_contact_sheet(
    items: list[tuple[Path, str]],
    out_path: Path,
    cols: int = 3,
    thumb_w: int = 640,
) -> Path:
    """Stitch labeled preview tiles into a crisp dark-themed contact sheet PNG."""
    if not items:
        raise ValueError("No preview images to stitch into a contact sheet")

    cols = max(1, min(cols, len(items)))
    rows = int(math.ceil(len(items) / cols))

    with Image.open(items[0][0]) as first:
        src_w, src_h = first.size
    thumb_h = max(1, int(round(thumb_w * (src_h / max(1, src_w)))))

    header_h = 34
    pad = 16
    tile_w = thumb_w
    tile_h = thumb_h + header_h

    sheet_w = pad + cols * (tile_w + pad)
    sheet_h = pad + rows * (tile_h + pad)

    sheet = Image.new("RGB", (sheet_w, sheet_h), (10, 14, 23))
    draw = ImageDraw.Draw(sheet)
    font = _load_label_font(17)

    for idx, (img_path, label) in enumerate(items):
        r, c = divmod(idx, cols)
        x = pad + c * (tile_w + pad)
        y = pad + r * (tile_h + pad)

        # Tile frame & header background.
        draw.rectangle(
            [x - 1, y - 1, x + tile_w + 1, y + tile_h + 1],
            fill=(20, 28, 46),
            outline=(42, 58, 88),
            width=1,
        )
        draw.text((x + 10, y + 7), label, fill=(242, 246, 252), font=font)

        with Image.open(img_path) as im:
            thumb = im.convert("RGB").resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
            sheet.paste(thumb, (x, y + header_h))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")
    return out_path


def _select_scenes(timeline: dict[str, Any], scene_ids: list[str] | None) -> list[dict[str, Any]]:
    wanted = {s.lower() for s in scene_ids} if scene_ids else None
    scenes = [
        s for s in timeline.get("scenes", []) if wanted is None or str(s["id"]).lower() in wanted
    ]
    if not scenes:
        raise ValueError("No matching scenes found for preview")
    return scenes


def _pick_mp4_sample_time(scene_data: dict[str, Any]) -> float:
    start = float(scene_data["start"])
    dur = max(0.0, float(scene_data["duration"]))
    end = start + dur
    cues = scene_data.get("cues", [])
    # Prefer the settled hero state (just before the scene ends, or inside its final hold)
    for cue in reversed(cues):
        if cue.get("kind") == "hold" and float(cue["end"]) - float(cue["start"]) >= 0.15:
            return 0.5 * (float(cue["start"]) + float(cue["end"]))
    speech = [c for c in cues if c.get("kind") == "speech"]
    if speech:
        last = speech[-1]
        return max(start + 0.1, min(end - 0.15, float(last["end"]) - 0.25))
    return max(start, end - 0.3)


def render_previews(
    project_dir: str | Path,
    timeline: dict[str, Any],
    scene_ids: list[str] | None = None,
    make_sheet: bool = True,
    from_mp4: bool = False,
    all_moments: bool = False,
    backend_mode: BackendMode = "auto",
) -> dict[str, Any]:
    """Render direct keyframe previews (<1s) or extract stills from the final MP4."""
    t0 = time.monotonic()
    root = Path(project_dir).resolve()
    preview_dir = root / "build" / "preview"
    preview_dir.mkdir(parents=True, exist_ok=True)

    scenes = _select_scenes(timeline, scene_ids)
    items: list[tuple[Path, str]] = []

    if from_mp4:
        slug = str(timeline["slug"])
        mp4_path = root / "out" / f"{slug}.mp4"
        if not mp4_path.is_file():
            raise FileNotFoundError(f"Final video not found: {mp4_path} (run `explainervids assemble` first)")

        for s in scenes:
            sid = str(s["id"])
            global_t = _pick_mp4_sample_time(s)
            out_png = preview_dir / f"final_{sid}.png"
            cmd = [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-ss",
                f"{global_t:.3f}",
                "-i",
                str(mp4_path),
                "-frames:v",
                "1",
                str(out_png),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode != 0:
                raise RuntimeError(
                    f"ffmpeg preview seek failed for {sid} at {global_t:.2f}s: {res.stderr.strip()}"
                )
            items.append((out_png, f"{sid}  MP4 @ {global_t:.2f}s"))

        sheet_path: Path | None = None
        if make_sheet and items:
            sheet_path = _build_contact_sheet(items, preview_dir / "final_sheet.png", cols=3)

        return {
            "mode": "mp4",
            "images": [str(p) for p, _ in items],
            "sheet": str(sheet_path) if sheet_path else None,
            "count": len(items),
            "elapsed_s": round(time.monotonic() - t0, 3),
        }

    # Direct keyframe mode: jump straight to scene.check_times() using one shared backend.
    width = int(timeline.get("width", WIDTH))
    height = int(timeline.get("height", HEIGHT))

    with RenderBackend(width=width, height=height, mode=backend_mode) as backend:
        canvas = backend.canvas
        backend_used = backend.active_mode
        for s in scenes:
            sid = str(s["id"])
            dur = max(0.0, float(s["duration"]))
            scene = build_scene_instance(root, s, timeline, theme=DEFAULT_THEME)
            all_times = scene.check_times() or [dur * 0.5]
            times = all_times if all_moments else [all_times[-1]]

            for idx, raw_t in enumerate(times):
                t = max(0.0, min(dur, float(raw_t)))
                scene.draw(canvas, t, None)
                out_png = preview_dir / (f"{sid}_{idx}.png" if all_moments else f"{sid}.png")
                backend.save_png(out_png)
                lbl = f"{sid} [{idx}]  t={t:.2f}s" if all_moments else f"{sid}  t={t:.2f}s"
                items.append((out_png, lbl))

    sheet_path = None
    if make_sheet and items:
        sheet_path = _build_contact_sheet(items, preview_dir / "contact_sheet.png", cols=3)

    return {
        "mode": "direct",
        "backend_used": backend_used,
        "images": [str(p) for p, _ in items],
        "sheet": str(sheet_path) if sheet_path else None,
        "count": len(items),
        "elapsed_s": round(time.monotonic() - t0, 3),
    }

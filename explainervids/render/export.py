"""Export a finished build as a publish folder: the video, its captions, a poster, and named stills."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from explainervids.audio.tts import load_project_config


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _grab(video: Path, t: float, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(video), "-frames:v", "1", str(out)]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Still extraction failed for {out}: {res.stderr.strip()}")


_SPEC = re.compile(r"^\s*(?P<cue>[^+\-\s]+)\s*(?:(?P<sign>[+-])\s*(?P<off>[0-9.]+))?\s*$")


def resolve_stills(timeline: dict[str, Any], stills: dict[str, str]) -> list[tuple[str, float]]:
    """Map `{"cards/ch{chapter}.png": "*.card+2"}` to (path, seconds) pairs.

    Each value is a cue id or glob plus an optional offset in seconds from the cue's start. The path may use
    {chapter} (chapter number, else its index), {scene}, {cue} and {n} (1-based match count for that entry).
    """
    numbers = {ch["index"]: ch.get("number") or ch["index"] for ch in timeline.get("chapters", [])}
    out: list[tuple[str, float]] = []
    for pattern, spec in stills.items():
        m = _SPEC.match(str(spec))
        if not m:
            raise ValueError(f"Bad still spec {spec!r} for {pattern!r} (expected CUE or CUE+SECONDS)")
        off = float(m.group("off") or 0.0) * (-1.0 if m.group("sign") == "-" else 1.0)
        n = 0
        for sc in timeline.get("scenes", []):
            for cue in sc.get("cues", []):
                if fnmatch.fnmatchcase(str(cue["id"]), m.group("cue")):
                    n += 1
                    path = pattern.format(chapter=numbers.get(sc["chapter_index"], sc["chapter_index"]),
                                          scene=sc["id"], cue=cue["id"], n=n)
                    t = min(float(cue["start"]) + off, float(sc["end"]) - 0.05)
                    out.append((path, t))
        if n == 0:
            raise ValueError(f"Still {pattern!r}: no cue matches {m.group('cue')!r}")
    return out


def export_project(
    project_dir: str | Path,
    timeline: dict[str, Any],
    out_dir: str | Path | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Write <out>/<name>.mp4 (chapters included), <name>.vtt, poster.png and the stills set in project.json.

    project.json:  "export": {"dir": "out_web", "name": "lesson", "poster": "s01.1+1.5",
                              "stills": {"cards/ch{chapter}.png": "*.card+2"}}
    """
    root = Path(project_dir).resolve()
    cfg = load_project_config(root)["export"]
    slug = str(timeline["slug"])
    out = Path(out_dir or cfg.get("dir") or root / "out" / "export")
    if not out.is_absolute():
        out = root / out
    name = name or str(cfg.get("name") or slug)

    src_mp4 = root / "out" / f"{slug}.mp4"
    src_vtt = root / "out" / f"{slug}.vtt"
    if not src_mp4.is_file():
        raise FileNotFoundError(f"Missing {src_mp4} (run `explainervids assemble` first)")
    if (root / "build" / "timeline.json").stat().st_mtime > src_mp4.stat().st_mtime:
        raise RuntimeError(f"{src_mp4} is older than build/timeline.json: render and assemble again first")

    out.mkdir(parents=True, exist_ok=True)
    mp4 = out / f"{name}.mp4"
    _link_or_copy(src_mp4, mp4)
    if src_vtt.is_file():
        _link_or_copy(src_vtt, out / f"{name}.vtt")

    poster = out / "poster.png"
    if cfg.get("poster"):
        _grab(mp4, resolve_stills(timeline, {"poster.png": str(cfg["poster"])})[0][1], poster)
    else:
        _link_or_copy(root / "out" / f"{slug}-poster.png", poster)

    stills = resolve_stills(timeline, dict(cfg.get("stills") or {}))
    for rel, t in stills:
        _grab(mp4, t, out / rel)
    return {"dir": str(out), "video": str(mp4), "poster": str(poster), "stills": [rel for rel, _ in stills]}

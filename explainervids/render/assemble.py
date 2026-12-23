"""Instant `-c:v copy` video assembler, poster extraction, and ffprobe/audio final checks."""

from __future__ import annotations

import json
import math
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np


def _escape_concat_path(path: Path) -> str:
    return str(path.resolve()).replace("'", r"'\''")


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in ("0/0", "N/A"):
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        d = float(den)
        return float(num) / d if d != 0 else 0.0
    return float(rate_str)


def _measure_audio_rms_dbfs(video_path: Path) -> float:
    """Decode muxed audio stream from MP4 via ffmpeg and compute RMS in dBFS."""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "f32le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0 or not proc.stdout:
        return -120.0
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    if samples.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
    if rms <= 1e-10:
        return -120.0
    return round(20.0 * math.log10(rms), 2)


def _pick_poster_timestamp(timeline: dict[str, Any]) -> float:
    total_dur = max(0.0, float(timeline.get("duration", 0.0)))
    if total_dur <= 0.1:
        return 0.0
    scenes = timeline.get("scenes") or []
    # Prefer the midpoint of the first speech cue if it sits cleanly inside the first 25% of the video.
    if scenes:
        for cue in scenes[0].get("cues", []):
            if cue.get("kind") == "speech":
                mid = 0.5 * (float(cue["start"]) + float(cue["end"]))
                if 0.2 <= mid <= max(0.2, total_dur - 0.1):
                    return mid
    return max(0.0, min(total_dur - 0.1, total_dur * 0.15))


def final_check(
    project_dir: str | Path,
    timeline: dict[str, Any],
    out_mp4: str | Path | None = None,
    strict: bool = True,
) -> dict[str, Any]:
    """Verify assembled MP4 resolution, fps, duration, non-silent audio, captions, and poster."""
    root = Path(project_dir).resolve()
    slug = str(timeline["slug"])
    mp4_path = Path(out_mp4) if out_mp4 is not None else (root / "out" / f"{slug}.mp4")
    vtt_path = root / "out" / f"{slug}.vtt"
    srt_path = root / "out" / f"{slug}.srt"
    poster_path = root / "out" / f"{slug}-poster.png"

    errors: list[str] = []
    if not mp4_path.is_file():
        errors.append(f"Missing output video: {mp4_path}")
        report = {"passed": False, "errors": errors, "video": str(mp4_path)}
        check_path = root / "build" / "final_check.json"
        check_path.parent.mkdir(parents=True, exist_ok=True)
        check_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if strict:
            raise RuntimeError(f"Final check failed: {'; '.join(errors)}")
        return report

    probe_cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(mp4_path),
    ]
    res = subprocess.run(probe_cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {mp4_path}: {res.stderr.strip()}")

    probe = json.loads(res.stdout)
    streams = probe.get("streams", [])
    fmt = probe.get("format", {})

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    expected_w = int(timeline.get("width", 1920))
    expected_h = int(timeline.get("height", 1080))
    expected_fps = float(timeline.get("fps", 30))
    expected_dur = float(timeline.get("duration", 0.0))

    actual_w = int(v_stream.get("width", 0)) if v_stream else 0
    actual_h = int(v_stream.get("height", 0)) if v_stream else 0
    actual_fps = _parse_fps(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate")) if v_stream else 0.0
    actual_dur = float(fmt.get("duration") or (v_stream.get("duration") if v_stream else 0.0) or 0.0)
    dur_diff = abs(actual_dur - expected_dur)

    if v_stream is None:
        errors.append("No video stream found")
    else:
        if actual_w != expected_w or actual_h != expected_h:
            errors.append(f"Resolution mismatch: got {actual_w}x{actual_h}, expected {expected_w}x{expected_h}")
        if abs(actual_fps - expected_fps) > 0.15:
            errors.append(f"FPS mismatch: got {actual_fps:.3f}, expected {expected_fps:.3f}")
        expected_frames = int(timeline.get("frames") or 0)
        actual_frames = int(v_stream.get("nb_frames") or 0)
        if expected_frames and actual_frames != expected_frames:
            errors.append(f"Frame count mismatch: got {actual_frames}, timeline has {expected_frames} (picture and sound drift apart)")
        if dur_diff > 0.25:
            errors.append(
                f"Duration mismatch: got {actual_dur:.3f}s vs timeline {expected_dur:.3f}s (diff {dur_diff:.3f}s > 0.25s)"
            )

    audio_rms_dbfs = _measure_audio_rms_dbfs(mp4_path) if a_stream is not None else -120.0
    is_silent_backend = str(timeline.get("tts_backend", "")).lower() == "silent"
    has_speech = any(
        c.get("kind") == "speech"
        for s in timeline.get("scenes", [])
        for c in s.get("cues", [])
    )

    if a_stream is None:
        errors.append("No audio stream found")
    elif has_speech and not is_silent_backend and audio_rms_dbfs < -55.0:
        errors.append(f"Audio stream appears silent (RMS={audio_rms_dbfs:.1f} dBFS)")

    if has_speech:
        if not vtt_path.is_file() or vtt_path.stat().st_size == 0:
            errors.append(f"Missing or empty VTT captions: {vtt_path}")
        if not srt_path.is_file() or srt_path.stat().st_size == 0:
            errors.append(f"Missing or empty SRT captions: {srt_path}")

    if not poster_path.is_file() or poster_path.stat().st_size == 0:
        errors.append(f"Missing or empty poster image: {poster_path}")

    report = {
        "passed": len(errors) == 0,
        "video": str(mp4_path),
        "poster": str(poster_path),
        "size_bytes": mp4_path.stat().st_size,
        "width": actual_w,
        "height": actual_h,
        "fps": round(actual_fps, 3),
        "duration_s": round(actual_dur, 3),
        "expected_duration_s": round(expected_dur, 3),
        "duration_diff_s": round(dur_diff, 3),
        "video_codec": v_stream.get("codec_name") if v_stream else None,
        "audio_codec": a_stream.get("codec_name") if a_stream else None,
        "audio_rms_dbfs": audio_rms_dbfs,
        "silent_backend": is_silent_backend,
        "vtt_exists": vtt_path.is_file() and vtt_path.stat().st_size > 0,
        "srt_exists": srt_path.is_file() and srt_path.stat().st_size > 0,
        "errors": errors,
    }

    check_path = root / "build" / "final_check.json"
    check_path.parent.mkdir(parents=True, exist_ok=True)
    check_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if strict and errors:
        raise RuntimeError(f"Final check failed for {mp4_path}:\n  - " + "\n  - ".join(errors))

    return report


def assemble_video(
    project_dir: str | Path,
    timeline: dict[str, Any],
    strict_check: bool = True,
) -> dict[str, Any]:
    """Concatenate per-scene MP4s with `-c:v copy`, mux narration + chapters, extract poster, and verify."""
    t0 = time.monotonic()
    root = Path(project_dir).resolve()
    slug = str(timeline["slug"])

    video_dir = root / "build" / "video"
    narration_wav = root / "build" / "audio" / "narration.wav"
    chapters_ffmeta = root / "build" / "chapters.ffmeta"
    out_dir = root / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    out_mp4 = out_dir / f"{slug}.mp4"
    tmp_mp4 = out_dir / f".{slug}.{os.getpid()}.tmp.mp4"
    poster_png = out_dir / f"{slug}-poster.png"

    if not narration_wav.is_file():
        raise FileNotFoundError(f"Missing narration audio: {narration_wav} (run `explainervids timeline` first)")
    if not chapters_ffmeta.is_file():
        raise FileNotFoundError(f"Missing chapter metadata: {chapters_ffmeta} (run `explainervids timeline` first)")

    scene_mp4s: list[Path] = []
    for s in timeline.get("scenes", []):
        p = video_dir / f"{s['id']}.mp4"
        if not p.is_file() or p.stat().st_size == 0:
            raise FileNotFoundError(f"Missing rendered scene MP4: {p} (run `explainervids render` first)")
        scene_mp4s.append(p)

    if not scene_mp4s:
        raise ValueError("Timeline contains no scenes to assemble")

    concat_txt = video_dir / "concat.txt"
    concat_lines = [f"file '{_escape_concat_path(p)}'" for p in scene_mp4s]
    concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    mux_cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_txt),
        "-i",
        str(narration_wav),
        "-i",
        str(chapters_ffmeta),
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-map_metadata",
        "2",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(tmp_mp4),
    ]
    res = subprocess.run(mux_cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        tmp_mp4.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg assemble failed (rc={res.returncode}): {res.stderr.strip()}")
    tmp_mp4.replace(out_mp4)

    # Extract poster frame via fast input seek.
    poster_t = _pick_poster_timestamp(timeline)
    poster_cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-ss",
        f"{poster_t:.3f}",
        "-i",
        str(out_mp4),
        "-frames:v",
        "1",
        str(poster_png),
    ]
    pres = subprocess.run(poster_cmd, capture_output=True, text=True, check=False)
    if pres.returncode != 0:
        raise RuntimeError(f"Poster extraction failed (rc={pres.returncode}): {pres.stderr.strip()}")

    check = final_check(root, timeline, out_mp4=out_mp4, strict=strict_check)
    elapsed = time.monotonic() - t0
    return {
        "output": str(out_mp4),
        "poster": str(poster_png),
        "poster_time_s": round(poster_t, 3),
        "elapsed_s": round(elapsed, 3),
        "check": check,
    }

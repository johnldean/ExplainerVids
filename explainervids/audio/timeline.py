"""Timeline builder, sample-accurate narration mixer, captions (.vtt/.srt), and chapter metadata."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from explainervids.audio.tts import load_project_config
from explainervids.script import format_srt_ts, format_vtt_ts, parse_script, wrap_caption

MIX_SAMPLE_RATE = 48000


def _upsample_audio(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample 1D float32 audio cleanly without scipy dependency."""
    mono = np.asarray(samples, dtype=np.float32)
    if mono.ndim > 1:
        mono = np.mean(mono, axis=1, dtype=np.float32)
    if src_sr == dst_sr or mono.size == 0:
        return mono.astype(np.float32, copy=False)

    # Exact 2x upsample (24 kHz -> 48 kHz) via windowed-sinc FIR interpolation.
    if dst_sr == src_sr * 2:
        n = mono.size
        up = np.zeros(n * 2, dtype=np.float32)
        up[0::2] = mono
        # 15-tap half-band windowed sinc kernel centered on odd samples.
        half = 7
        k = np.arange(-half, half + 1, dtype=np.float64) + 0.5
        sinc = np.sinc(k)
        window = np.hanning(len(k) + 2)[1:-1]
        kernel = (sinc * window)
        kernel /= np.sum(kernel)
        padded = np.pad(mono, (half, half + 1), mode="edge")
        # Convolve to produce interpolated odd samples.
        interp = np.convolve(padded, kernel[::-1], mode="valid")[:n]
        up[1::2] = interp.astype(np.float32)
        return up

    n_out = max(1, int(round(mono.size * (dst_sr / src_sr))))
    x_old = np.linspace(0.0, 1.0, mono.size, dtype=np.float64)
    x_new = np.linspace(0.0, 1.0, n_out, dtype=np.float64)
    return np.interp(x_new, x_old, mono).astype(np.float32)


def _escape_ffmeta(value: str) -> str:
    """Escape special characters according to FFmpeg FFMETADATA1 rules."""
    out = value.replace("\\", "\\\\")
    out = out.replace("=", "\\=").replace(";", "\\;").replace("#", "\\#")
    out = out.replace("\n", "\\\n")
    return out


def _write_vtt(path: Path, speech_cues: list[dict[str, Any]]) -> None:
    lines: list[str] = ["WEBVTT", ""]
    for idx, cue in enumerate(speech_cues, start=1):
        start_ts = format_vtt_ts(float(cue["start"]))
        end_ts = format_vtt_ts(float(cue["end"]))
        lines.append(str(idx))
        lines.append(f"{start_ts} --> {end_ts}")
        lines.append(wrap_caption(str(cue["text"])))
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_srt(path: Path, speech_cues: list[dict[str, Any]]) -> None:
    lines: list[str] = []
    for idx, cue in enumerate(speech_cues, start=1):
        start_ts = format_srt_ts(float(cue["start"]))
        end_ts = format_srt_ts(float(cue["end"]))
        lines.append(str(idx))
        lines.append(f"{start_ts} --> {end_ts}")
        lines.append(wrap_caption(str(cue["text"])))
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_chapters_ffmeta(path: Path, title: str, chapters: list[dict[str, Any]]) -> None:
    lines: list[str] = [
        ";FFMETADATA1",
        f"title={_escape_ffmeta(title)}",
        "",
    ]
    for ch in chapters:
        start_ms = max(0, int(round(float(ch["start"]) * 1000.0)))
        end_ms = max(start_ms + 1, int(round(float(ch["end"]) * 1000.0)))
        lines.extend(
            [
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={start_ms}",
                f"END={end_ms}",
                f"title={_escape_ffmeta(str(ch['title']))}",
                "",
            ]
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


_GENERIC_STOPS = {"q": "Quiz", "quiz": "Quiz", "practice": "Practice", "question": "Questions",
                  "questions": "Questions", "question break": "Questions"}


def stop_label(stop: dict[str, Any], stop_name: str = "") -> str:
    """Player name for a question stop: a bare heading (`# Q`, `# Practice`) becomes "<name> <n>"; others keep their text."""
    generic = _GENERIC_STOPS.get(str(stop["title"]).strip().lower())
    if generic is None:
        return str(stop["title"])
    return f"{stop_name or generic} {stop['index']}"


def _player_chapters(
    chapters: list[dict[str, Any]], stops: list[dict[str, Any]], stop_name: str = ""
) -> list[dict[str, Any]]:
    """Player chapter list: each chapter split at its stops, so a player's chapter menu can jump to every stop."""
    out: list[dict[str, Any]] = []
    for ch in chapters:
        name = f"{ch['number']}. {ch['title']}" if ch.get("number") else str(ch["title"])
        t = float(ch["start"])
        for st in (s for s in stops if s["chapter_index"] == ch["index"]):
            if float(st["start"]) > t + 1e-6:
                out.append({"title": name, "start": t, "end": float(st["start"])})
            out.append({"title": stop_label(st, stop_name), "start": float(st["start"]), "end": float(st["end"])})
            t = float(st["end"])
        if float(ch["end"]) > t + 1e-6:
            out.append({"title": name, "start": t, "end": float(ch["end"])})
    return out


def load_timeline(project_dir: str | Path) -> dict[str, Any]:
    """Load build/timeline.json for a project."""
    p = Path(project_dir).resolve() / "build" / "timeline.json"
    if not p.is_file():
        raise FileNotFoundError(f"Timeline not found: {p} (run `explainervids timeline` first)")
    return json.loads(p.read_text(encoding="utf-8"))


def build_timeline(
    project_dir: str | Path,
    scene_head: float | None = None,
    line_gap: float | None = None,
    scene_tail: float | None = None,
) -> dict[str, Any]:
    """Build timeline.json, narration.wav, .vtt, .srt, and chapters.ffmeta from measured WAVs."""
    t0 = time.monotonic()
    root = Path(project_dir).resolve()
    script = parse_script(root / "SCRIPT.md")
    config = load_project_config(root, script=script)

    fps = int(config["fps"])
    width = int(config["width"])
    height = int(config["height"])
    slug = str(config["slug"])
    title = str(config["title"])

    timing = config["timing"]
    head_s = float(timing["scene_head"] if scene_head is None else scene_head)
    gap_s = float(timing["line_gap"] if line_gap is None else line_gap)
    tail_s = float(timing["scene_tail"] if scene_tail is None else scene_tail)

    lines_dir = root / "build" / "audio" / "lines"
    detected_backend = config["tts_backend"]

    scenes_out: list[dict[str, Any]] = []
    speech_cues_out: list[dict[str, Any]] = []
    chapter_spans: dict[int, dict[str, Any]] = {}
    stop_spans: dict[int, dict[str, Any]] = {}
    chapter_numbers = {ch.index: ch.number for ch in script.chapters}

    cursor_frames = 0

    for sc in script.scenes:
        scene_start = cursor_frames / fps
        local_t = head_s
        cues_out: list[dict[str, Any]] = []

        for idx, cue in enumerate(sc.cues):
            if cue.kind == "hold":
                dur = max(0.0, float(cue.hold_sec))
                c_local_start = local_t
                c_local_end = local_t + dur
                c_start = scene_start + c_local_start
                c_end = scene_start + c_local_end
                cues_out.append(
                    {
                        "id": cue.id,
                        "kind": "hold",
                        "note": cue.note,
                        "start": round(c_start, 6),
                        "end": round(c_end, 6),
                        "duration": round(dur, 6),
                        "local_start": round(c_local_start, 6),
                        "local_end": round(c_local_end, 6),
                    }
                )
                local_t = c_local_end
            else:
                wav_path = lines_dir / f"{cue.id}.wav"
                if not wav_path.is_file():
                    raise FileNotFoundError(
                        f"Missing line audio for cue {cue.id}: {wav_path} (run `explainervids tts` first)"
                    )
                info = sf.info(str(wav_path))
                dur = float(info.duration)

                # Track actual backend if line metadata is present.
                meta_path = lines_dir / f"{cue.id}.json"
                if meta_path.is_file():
                    try:
                        m = json.loads(meta_path.read_text(encoding="utf-8"))
                        if m.get("backend"):
                            detected_backend = str(m["backend"])
                    except (OSError, json.JSONDecodeError):
                        pass

                c_local_start = local_t
                c_local_end = local_t + dur
                c_start = scene_start + c_local_start
                c_end = scene_start + c_local_end
                rel_wav = str(wav_path.relative_to(root))
                cue_entry = {
                    "id": cue.id,
                    "kind": "speech",
                    "speaker": cue.speaker,
                    "text": cue.text,
                    "caption": sc.captions and (config["captions"]["stops"] or not sc.stop),
                    "start": round(c_start, 6),
                    "end": round(c_end, 6),
                    "duration": round(dur, 6),
                    "local_start": round(c_local_start, 6),
                    "local_end": round(c_local_end, 6),
                    "wav": rel_wav,
                }
                cues_out.append(cue_entry)
                if cue_entry["caption"]:
                    speech_cues_out.append(cue_entry)
                local_t = c_local_end

                if idx + 1 < len(sc.cues) and sc.cues[idx + 1].kind == "speech":
                    local_t += gap_s

        raw_scene_dur = local_t + tail_s
        # Quantize scene length to exact whole video frames so concat stays sample-locked.
        scene_frames = max(1, int(round(raw_scene_dur * fps)))
        scene_dur = scene_frames / fps
        scene_end = (cursor_frames + scene_frames) / fps

        scenes_out.append(
            {
                "id": sc.id,
                "title": sc.title,
                "chapter_index": sc.chapter_index,
                "chapter_title": sc.chapter_title,
                "stop": sc.stop,
                "start": round(scene_start, 6),
                "end": round(scene_end, 6),
                "duration": round(scene_dur, 6),
                "frames": scene_frames,
                "cues": cues_out,
            }
        )

        if sc.chapter_index not in chapter_spans:
            chapter_spans[sc.chapter_index] = {
                "index": sc.chapter_index,
                "title": sc.chapter_title,
                "number": chapter_numbers.get(sc.chapter_index),
                "start": round(scene_start, 6),
                "end": round(scene_end, 6),
            }
        else:
            chapter_spans[sc.chapter_index]["end"] = round(scene_end, 6)

        if sc.stop:
            if sc.stop not in stop_spans:
                stop_spans[sc.stop] = {
                    "index": sc.stop,
                    "title": sc.stop_title,
                    "chapter_index": sc.chapter_index,
                    "start": round(scene_start, 6),
                    "end": round(scene_end, 6),
                    "scene_ids": [],
                }
            stop_spans[sc.stop]["end"] = round(scene_end, 6)
            stop_spans[sc.stop]["scene_ids"].append(sc.id)

        cursor_frames += scene_frames

    total_frames = cursor_frames
    total_duration = total_frames / fps
    chapters_out = [chapter_spans[k] for k in sorted(chapter_spans)]
    stops_out = [stop_spans[k] for k in sorted(stop_spans)]

    timeline: dict[str, Any] = {
        "slug": slug,
        "title": title,
        "fps": fps,
        "width": width,
        "height": height,
        "duration": round(total_duration, 6),
        "frames": total_frames,
        "tts_backend": detected_backend,
        "timing": {
            "scene_head": head_s,
            "line_gap": gap_s,
            "scene_tail": tail_s,
        },
        "chapters": chapters_out,
        "stops": stops_out,
        "scenes": scenes_out,
    }

    # Write build/timeline.json atomically.
    build_dir = root / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    tl_path = build_dir / "timeline.json"
    tmp_tl = tl_path.with_name(f".timeline.{os.getpid()}.tmp.json")
    tmp_tl.write_text(json.dumps(timeline, indent=2) + "\n", encoding="utf-8")
    tmp_tl.replace(tl_path)

    # Mix build/audio/narration.wav with exact sample-accurate placement and NO global normalization.
    n_out_samples = max(1, int(round(total_duration * MIX_SAMPLE_RATE)))
    mix_mono = np.zeros(n_out_samples, dtype=np.float32)

    for cue in speech_cues_out:
        wav_path = root / cue["wav"]
        data, src_sr = sf.read(str(wav_path), dtype="float32", always_2d=False)
        resampled = _upsample_audio(data, int(src_sr), MIX_SAMPLE_RATE)
        pos = int(round(float(cue["start"]) * MIX_SAMPLE_RATE))
        if pos >= n_out_samples:
            continue
        end = min(n_out_samples, pos + resampled.size)
        mix_mono[pos:end] += resampled[: end - pos]

    np.clip(mix_mono, -1.0, 1.0, out=mix_mono)
    stereo = np.column_stack((mix_mono, mix_mono))

    narration_path = build_dir / "audio" / "narration.wav"
    narration_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_wav = narration_path.with_name(f".narration.{os.getpid()}.tmp.wav")
    sf.write(str(tmp_wav), stereo, MIX_SAMPLE_RATE, subtype="PCM_16")
    tmp_wav.replace(narration_path)

    # Write captions and chapter metadata.
    out_dir = root / "out"
    vtt_path = out_dir / f"{slug}.vtt"
    srt_path = out_dir / f"{slug}.srt"
    ffmeta_path = build_dir / "chapters.ffmeta"

    _write_vtt(vtt_path, speech_cues_out)
    _write_srt(srt_path, speech_cues_out)
    _write_chapters_ffmeta(ffmeta_path, title, _player_chapters(chapters_out, stops_out, config["stop_name"]))

    timeline["_meta"] = {
        "timeline_path": str(tl_path),
        "narration_path": str(narration_path),
        "vtt_path": str(vtt_path),
        "srt_path": str(srt_path),
        "ffmeta_path": str(ffmeta_path),
        "elapsed_s": round(time.monotonic() - t0, 3),
    }
    return timeline

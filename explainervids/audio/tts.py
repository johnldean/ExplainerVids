"""Parallel Kokoro-ONNX TTS synthesis with SHA1 line caching and per-line normalization."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import re
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from explainervids.audio.models import ensure_kokoro_models
from explainervids.script import Cue, ScriptDoc, parse_script
from explainervids.theme import FPS, HEIGHT, WIDTH

SAMPLE_RATE = 24000

_DEFAULT_TIMING = {
    "scene_head": 0.35,
    "line_gap": 0.28,
    "scene_tail": 0.45,
}

_DEFAULT_VIDEO = {
    "preset": "veryfast",
    "crf": 17,
}

# Worker-local Kokoro instance initialized once per process.
_WORKER_KOKORO: Any = None


def load_project_config(project_dir: str | Path, script: ScriptDoc | None = None) -> dict[str, Any]:
    """Load project.json merged with defaults, optional SCRIPT.md metadata, and pronounce.json."""
    root = Path(project_dir).resolve()
    cfg_path = root / "project.json"
    raw: dict[str, Any] = {}
    if cfg_path.is_file():
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))

    meta = script.metadata if script is not None else {}

    slug = str(raw.get("slug") or root.name)
    default_title = (
        script.title
        if script is not None and script.title
        else root.name.replace("-", " ").replace("_", " ").title()
    )
    title = str(raw.get("title") or default_title)
    voice = str(raw.get("voice") or meta.get("voice") or "af_heart")
    speed = float(raw.get("speed") if "speed" in raw else meta.get("speed", 1.1))
    fps = int(raw.get("fps") if "fps" in raw else meta.get("fps", FPS))
    width = int(raw.get("width") if "width" in raw else meta.get("width", WIDTH))
    height = int(raw.get("height") if "height" in raw else meta.get("height", HEIGHT))
    tts_backend = str(raw.get("tts_backend") or "kokoro").lower()
    lang = str(raw.get("lang") or "en-us")

    voices = dict(raw.get("voices") or {})

    pronounce: dict[str, str] = dict(raw.get("pronounce") or {})
    pronounce_path = root / "pronounce.json"
    if pronounce_path.is_file():
        extra = json.loads(pronounce_path.read_text(encoding="utf-8"))
        if isinstance(extra, dict):
            pronounce.update({str(k): str(v) for k, v in extra.items()})

    timing = dict(_DEFAULT_TIMING)
    if isinstance(raw.get("timing"), dict):
        for k in _DEFAULT_TIMING:
            if k in raw["timing"]:
                timing[k] = float(raw["timing"][k])

    video = dict(_DEFAULT_VIDEO)
    if isinstance(raw.get("video"), dict):
        if "preset" in raw["video"]:
            video["preset"] = str(raw["video"]["preset"])
        if "crf" in raw["video"]:
            video["crf"] = int(raw["video"]["crf"])

    captions = {"stops": True}
    if isinstance(raw.get("captions"), dict) and "stops" in raw["captions"]:
        captions["stops"] = bool(raw["captions"]["stops"])

    return {
        "slug": slug,
        "title": title,
        "voice": voice,
        "speed": speed,
        "fps": fps,
        "width": width,
        "height": height,
        "tts_backend": tts_backend,
        "lang": lang,
        "voices": voices,
        "pronounce": pronounce,
        "timing": timing,
        "video": video,
        "captions": captions,
        "stop_name": str(raw.get("stop_name") or ""),
        "export": dict(raw.get("export") or {}),
    }


def apply_pronounce(text: str, pronounce: dict[str, str] | None) -> str:
    """Apply pronunciation substitutions (plain terms or `re:<pattern>` regex rules)."""
    if not pronounce:
        return text
    out = text
    # Sort longer keys first so multi-word phrases replace before shorter substrings.
    items = sorted(pronounce.items(), key=lambda kv: len(kv[0]), reverse=True)
    for key, repl in items:
        if not key:
            continue
        if key.startswith("re:"):
            pattern = re.compile(key[3:], re.IGNORECASE)
            out = pattern.sub(repl, out)
        else:
            pattern = re.compile(
                r"(?<![A-Za-z0-9_])" + re.escape(key) + r"(?![A-Za-z0-9_])",
                re.IGNORECASE,
            )
            out = pattern.sub(repl, out)
    return out


def cue_cache_key(
    text: str,
    spoken_text: str,
    voice: str,
    speed: float,
    backend: str,
    lang: str = "en-us",
) -> str:
    """Compute a deterministic SHA1 cache key for a single speech cue."""
    payload = {
        "v": 1,
        "text": text,
        "spoken": spoken_text,
        "voice": voice,
        "speed": round(float(speed), 4),
        "backend": backend,
        "lang": lang,
        "sr": SAMPLE_RATE,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha1(blob).hexdigest()


def trim_silence(
    audio: np.ndarray,
    sr: int = SAMPLE_RATE,
    thresh_db: float = -45.0,
    pad_ms: float = 35.0,
) -> np.ndarray:
    """Trim leading and trailing silence cleanly with short padding and smooth edge fades."""
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size == 0:
        return samples

    thresh = float(10.0 ** (thresh_db / 20.0))
    above = np.flatnonzero(np.abs(samples) > thresh)
    if above.size == 0:
        # Keep a brief slice if audio is near-silent so duration stays valid.
        return samples[: min(samples.size, int(sr * 0.25))]

    pad = int(round(sr * (pad_ms / 1000.0)))
    start = max(0, int(above[0]) - pad)
    end = min(samples.size, int(above[-1]) + 1 + pad)
    trimmed = samples[start:end].copy()

    # Apply 5 ms cosine fade-in/out to avoid boundary clicks.
    fade = min(int(round(sr * 0.005)), trimmed.size // 4)
    if fade > 1:
        ramp = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, fade, dtype=np.float32)))
        trimmed[:fade] *= ramp
        trimmed[-fade:] *= ramp[::-1]
    return trimmed


def normalize_line(
    audio: np.ndarray,
    target_dbfs: float = -16.0,
    peak_limit_dbfs: float = -1.0,
) -> np.ndarray:
    """Normalize a single narration line to target RMS dBFS with peak limiting."""
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size == 0:
        return samples

    peak = float(np.max(np.abs(samples)))
    if peak < 1e-7:
        return np.zeros_like(samples, dtype=np.float32)

    # Measure active RMS above -50 dBFS so short pauses inside a line don't skew loudness.
    active_thresh = 10.0 ** (-50.0 / 20.0)
    active = samples[np.abs(samples) > active_thresh]
    rms = float(np.sqrt(np.mean(active * active))) if active.size > 0 else float(
        np.sqrt(np.mean(samples * samples))
    )
    if rms < 1e-7:
        return samples

    target_rms = float(10.0 ** (target_dbfs / 20.0))
    gain = target_rms / rms
    # Cap extreme gain on very quiet clips.
    gain = min(gain, 10.0 ** (24.0 / 20.0))
    out = samples * np.float32(gain)

    peak_limit = float(10.0 ** (peak_limit_dbfs / 20.0))
    new_peak = float(np.max(np.abs(out)))
    if new_peak > peak_limit:
        # Smooth soft-knee limiter above knee to preserve target RMS without harsh clipping.
        knee = peak_limit * 0.80
        abs_out = np.abs(out)
        over = abs_out > knee
        if np.any(over):
            headroom = peak_limit - knee
            excess = (abs_out[over] - knee) / max(headroom, 1e-6)
            limited = knee + headroom * np.tanh(excess)
            out[over] = np.sign(out[over]) * limited
        # Final safety clamp to guarantee strict peak ceiling.
        out = np.clip(out, -peak_limit, peak_limit)

    return out.astype(np.float32, copy=False)


def _resample_linear(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or audio.size == 0:
        return audio.astype(np.float32, copy=False)
    n_out = max(1, int(round(audio.size * (dst_sr / src_sr))))
    x_old = np.linspace(0.0, 1.0, audio.size, dtype=np.float64)
    x_new = np.linspace(0.0, 1.0, n_out, dtype=np.float64)
    return np.interp(x_new, x_old, audio).astype(np.float32)


def _sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _init_kokoro_worker(model_path: str, voices_path: str) -> None:
    """Initialize one single-threaded ONNX Runtime Kokoro instance per worker process."""
    global _WORKER_KOKORO

    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    os.environ["NUMEXPR_NUM_THREADS"] = "1"

    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL

    session = ort.InferenceSession(
        model_path,
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )
    _WORKER_KOKORO = Kokoro.from_session(session, voices_path)


def _write_wav_and_meta(
    wav_path: Path,
    meta_path: Path,
    audio: np.ndarray,
    sr: int,
    job: dict[str, Any],
) -> dict[str, Any]:
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_wav = wav_path.with_name(f".{wav_path.name}.{os.getpid()}.tmp.wav")
    sf.write(str(tmp_wav), audio, sr, subtype="PCM_16")
    tmp_wav.replace(wav_path)

    duration = float(audio.size) / float(sr)
    audio_sha1 = _sha1_file(wav_path)
    meta = {
        "id": job["id"],
        "scene_id": job["scene_id"],
        "sha1": job["sha1"],
        "audio_sha1": audio_sha1,
        "text": job["text"],
        "spoken_text": job["spoken_text"],
        "voice": job["voice"],
        "speed": job["speed"],
        "backend": job["backend"],
        "lang": job["lang"],
        "sample_rate": sr,
        "duration": round(duration, 6),
    }
    tmp_meta = meta_path.with_name(f".{meta_path.name}.{os.getpid()}.tmp.json")
    tmp_meta.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    tmp_meta.replace(meta_path)
    return meta


def _synth_silent(job: dict[str, Any]) -> dict[str, Any]:
    words = len(re.findall(r"[A-Za-z0-9'-]+", job["text"]))
    eff_wpm = 152.0 * max(0.5, float(job["speed"]))
    est_sec = max(0.45, (words / eff_wpm) * 60.0)
    n_samples = max(1, int(round(est_sec * SAMPLE_RATE)))
    audio = np.zeros(n_samples, dtype=np.float32)
    return _write_wav_and_meta(Path(job["wav_path"]), Path(job["meta_path"]), audio, SAMPLE_RATE, job)


def _synth_kokoro_worker(job: dict[str, Any]) -> dict[str, Any]:
    global _WORKER_KOKORO
    if _WORKER_KOKORO is None:
        raise RuntimeError("Kokoro TTS worker was not initialized")

    samples, sr = _WORKER_KOKORO.create(
        job["spoken_text"],
        voice=job["voice"],
        speed=float(job["speed"]),
        lang=job["lang"],
        trim=True,
    )
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if int(sr) != SAMPLE_RATE:
        audio = _resample_linear(audio, int(sr), SAMPLE_RATE)
    audio = trim_silence(audio, sr=SAMPLE_RATE)
    audio = normalize_line(audio, target_dbfs=-16.0, peak_limit_dbfs=-1.0)
    return _write_wav_and_meta(Path(job["wav_path"]), Path(job["meta_path"]), audio, SAMPLE_RATE, job)


def _is_cached(wav_path: Path, meta_path: Path, expected_sha1: str) -> dict[str, Any] | None:
    if not wav_path.is_file() or not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if meta.get("sha1") != expected_sha1:
        return None
    return meta


def _prepare_jobs(
    project_dir: Path,
    script: ScriptDoc,
    config: dict[str, Any],
    backend: str,
    force: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    lines_dir = project_dir / "build" / "audio" / "lines"
    lines_dir.mkdir(parents=True, exist_ok=True)

    cached_metas: list[dict[str, Any]] = []
    pending_jobs: list[dict[str, Any]] = []

    pronounce: dict[str, str] = config["pronounce"]
    voices_map: dict[str, str] = config["voices"]
    default_voice: str = config["voice"]
    speed: float = float(config["speed"])
    lang: str = str(config["lang"])

    for cue in script.speech_cues:
        voice = str(voices_map.get(cue.speaker, default_voice))
        spoken = apply_pronounce(cue.text, pronounce)
        key = cue_cache_key(cue.text, spoken, voice, speed, backend, lang=lang)
        wav_path = lines_dir / f"{cue.id}.wav"
        meta_path = lines_dir / f"{cue.id}.json"

        if not force:
            existing = _is_cached(wav_path, meta_path, key)
            if existing is not None:
                existing["cached"] = True
                cached_metas.append(existing)
                continue

        pending_jobs.append(
            {
                "id": cue.id,
                "scene_id": cue.scene_id,
                "text": cue.text,
                "spoken_text": spoken,
                "voice": voice,
                "speed": speed,
                "backend": backend,
                "lang": lang,
                "sha1": key,
                "wav_path": str(wav_path),
                "meta_path": str(meta_path),
            }
        )

    return cached_metas, pending_jobs


def synthesize_project(
    project_dir: str | Path,
    workers: int | None = None,
    backend: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Synthesize all uncached speech cues in SCRIPT.md to build/audio/lines/<cue_id>.wav."""
    t0 = time.monotonic()
    root = Path(project_dir).resolve()
    script = parse_script(root / "SCRIPT.md")
    config = load_project_config(root, script=script)

    effective_backend = (backend or config["tts_backend"] or "kokoro").lower()
    if effective_backend not in ("kokoro", "silent"):
        raise ValueError(f"Unsupported tts_backend: {effective_backend!r} (expected 'kokoro' or 'silent')")

    cached_metas, pending_jobs = _prepare_jobs(root, script, config, effective_backend, force=force)
    synthesized_metas: list[dict[str, Any]] = []

    if pending_jobs:
        if effective_backend == "silent":
            for job in pending_jobs:
                meta = _synth_silent(job)
                meta["cached"] = False
                synthesized_metas.append(meta)
        else:
            model_path, voices_path = ensure_kokoro_models()
            default_workers = min(os.cpu_count() or 4, 6)
            n_workers = max(1, min(workers or default_workers, len(pending_jobs)))

            ctx = multiprocessing.get_context("spawn")
            with ProcessPoolExecutor(
                max_workers=n_workers,
                mp_context=ctx,
                initializer=_init_kokoro_worker,
                initargs=(str(model_path), str(voices_path)),
            ) as pool:
                futures = {pool.submit(_synth_kokoro_worker, job): job["id"] for job in pending_jobs}
                for fut in as_completed(futures):
                    meta = fut.result()
                    meta["cached"] = False
                    synthesized_metas.append(meta)

    by_id = {m["id"]: m for m in (cached_metas + synthesized_metas)}
    ordered = [by_id[cue.id] for cue in script.speech_cues]

    elapsed = time.monotonic() - t0
    return {
        "backend": effective_backend,
        "total": len(ordered),
        "synthesized": len(synthesized_metas),
        "cached": len(cached_metas),
        "elapsed_s": round(elapsed, 3),
        "lines": ordered,
    }

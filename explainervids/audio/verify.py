"""Two-pass faster-whisper TTS listening verification with smart normalization and caching."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from explainervids.audio.tts import load_project_config
from explainervids.script import parse_script

_WORKER_MODEL: Any = None

_ONES = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = (
    "",
    "",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
)

_STOPWORDS = frozenset(
    {
        "about",
        "above",
        "after",
        "again",
        "against",
        "also",
        "and",
        "are",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "can",
        "could",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "every",
        "for",
        "from",
        "further",
        "have",
        "having",
        "here",
        "into",
        "just",
        "more",
        "most",
        "not",
        "now",
        "only",
        "other",
        "our",
        "out",
        "over",
        "own",
        "same",
        "should",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "under",
        "until",
        "very",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "your",
    }
)

_CONTRACTIONS: tuple[tuple[str, str], ...] = (
    (r"\bcan't\b", "cannot"),
    (r"\bwon't\b", "will not"),
    (r"\bshan't\b", "shall not"),
    (r"\blet's\b", "let us"),
    (r"\bi'm\b", "i am"),
    (r"\bit's\b", "it is"),
    (r"\bthat's\b", "that is"),
    (r"\bthere's\b", "there is"),
    (r"\bhere's\b", "here is"),
    (r"\bwhat's\b", "what is"),
    (r"\bwho's\b", "who is"),
    (r"\bwhere's\b", "where is"),
    (r"\bwhen's\b", "when is"),
    (r"\bhow's\b", "how is"),
    (r"\bwe're\b", "we are"),
    (r"\bthey're\b", "they are"),
    (r"\byou're\b", "you are"),
    (r"\bdon't\b", "do not"),
    (r"\bdoesn't\b", "does not"),
    (r"\bdidn't\b", "did not"),
    (r"\bisn't\b", "is not"),
    (r"\baren't\b", "are not"),
    (r"\bwasn't\b", "was not"),
    (r"\bweren't\b", "were not"),
    (r"\bhaven't\b", "have not"),
    (r"\bhasn't\b", "has not"),
    (r"\bhadn't\b", "had not"),
    (r"\bwouldn't\b", "would not"),
    (r"\bcouldn't\b", "could not"),
    (r"\bshouldn't\b", "should not"),
    (r"\bmustn't\b", "must not"),
    (r"\b([a-z]+)'ll\b", r"\1 will"),
    (r"\b([a-z]+)'ve\b", r"\1 have"),
    (r"\b([a-z]+)'re\b", r"\1 are"),
    (r"\b([a-z]+)'d\b", r"\1 would"),
)

# Canonical spoken-form normalizations applied to BOTH reference and hypothesis.
_TECH_EQUIVS: tuple[tuple[str, str], ...] = (
    (r"\bframes\s+per\s+second\b", "f p s"),
    (r"\bfps\b", "f p s"),
    (r"\bten\s+eighty\s*p\b", "1080 p"),
    (r"\bseven\s+twenty\s*p\b", "720 p"),
    (r"\bfour\s*k\b", "4 k"),
    (r"\bgpu\b", "g p u"),
    (r"\bgpus\b", "g p u s"),
    (r"\bcpu\b", "c p u"),
    (r"\bcpus\b", "c p u s"),
    (r"\bpng\b", "p n g"),
    (r"\bpngs\b", "p n g s"),
    (r"\bjpeg\b", "j peg"),
    (r"\bjpg\b", "j peg"),
    (r"\bvtt\b", "v t t"),
    (r"\bsrt\b", "s r t"),
    (r"\bmp4\b", "m p 4"),
    (r"\bwav\b", "w a v"),
    (r"\brgb\b", "r g b"),
    (r"\brgba\b", "r g b a"),
    (r"\bapi\b", "a p i"),
    (r"\bcli\b", "c l i"),
    (r"\btts\b", "t t s"),
    (r"\burl\b", "u r l"),
    (r"\bjson\b", "j s o n"),
    (r"\bhtml\b", "h t m l"),
    (r"\bcss\b", "c s s"),
    (r"\bsksl\b", "s k s l"),
    (r"\bglsl\b", "g l s l"),
    (r"\bonnx\b", "o n n x"),
    (r"\bffmpeg\b", "f f m p e g"),
    (r"\bai\b", "a i"),
    (r"\bui\b", "u i"),
    (r"\bhd\b", "h d"),
    (r"\bms\b", "milliseconds"),
    (r"\btimes\b", "x"),
)


def int_to_words(n: int) -> str:
    """Convert an integer in 0..9999 into lowercase English words."""
    if n < 0:
        return "minus " + int_to_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] if ones == 0 else f"{_TENS[tens]} {_ONES[ones]}"
    if n < 1000:
        hundreds, rem = divmod(n, 100)
        head = f"{_ONES[hundreds]} hundred"
        return head if rem == 0 else f"{head} {int_to_words(rem)}"
    if n <= 9999:
        thousands, rem = divmod(n, 1000)
        head = f"{_ONES[thousands]} thousand"
        return head if rem == 0 else f"{head} {int_to_words(rem)}"
    return str(n)


def load_verify_equivs(project_dir: Path) -> list[tuple[str, str]]:
    """Load optional <project>/verify_equiv.json equivalence pairs."""
    p = project_dir / "verify_equiv.json"
    if not p.is_file():
        return []
    raw = json.loads(p.read_text(encoding="utf-8"))
    pairs: list[tuple[str, str]] = []
    if isinstance(raw, dict):
        if "pairs" in raw and isinstance(raw["pairs"], list):
            for item in raw["pairs"]:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    pairs.append((str(item[0]), str(item[1])))
        else:
            for k, v in raw.items():
                pairs.append((str(k), str(v)))
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                pairs.append((str(item[0]), str(item[1])))
    return pairs


def _expand_numbers(text: str) -> str:
    # Handle decimals like 3.14 -> "three point one four"
    def _dec_repl(m: re.Match[str]) -> str:
        whole = int(m.group(1))
        frac = " ".join(_ONES[int(ch)] for ch in m.group(2))
        whole_words = int_to_words(whole) if whole <= 9999 else m.group(1)
        return f"{whole_words} point {frac}"

    text = re.sub(r"\b(\d+)\.(\d+)\b", _dec_repl, text)

    # Handle integers with commas like 1,920 -> 1920
    text = re.sub(r"\b(\d{1,3}),(\d{3})\b", r"\1\2", text)

    # Handle integers 0..9999
    def _int_repl(m: re.Match[str]) -> str:
        val = int(m.group(0))
        if 0 <= val <= 9999:
            return int_to_words(val)
        return m.group(0)

    return re.sub(r"\b\d+\b", _int_repl, text)


def normalize_for_compare(
    text: str,
    equiv_pairs: list[tuple[str, str]] | None = None,
) -> list[str]:
    """Normalize reference or transcribed text into comparable word tokens."""
    s = text.lower()
    # Normalize curly quotes and dashes.
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u2014", " ").replace("\u2013", " ")

    # Apply project-specific equivalences early (both sides map variant -> canonical).
    if equiv_pairs:
        for src, dst in equiv_pairs:
            src_l = src.strip().lower()
            dst_l = dst.strip().lower()
            if src_l:
                pat = re.compile(
                    r"(?<![a-z0-9_])" + re.escape(src_l) + r"(?![a-z0-9_])",
                    re.IGNORECASE,
                )
                s = pat.sub(dst_l, s)

    # Expand contractions.
    for pat_s, repl in _CONTRACTIONS:
        s = re.sub(pat_s, repl, s)

    # Symbols and numeric unit suffixes.
    s = s.replace("%", " percent ")
    s = s.replace("&", " and ")
    s = re.sub(r"\b(\d+(?:\.\d+)?)x\b", r"\1 x", s)
    s = re.sub(r"\b(\d+)p\b", r"\1 p", s)
    s = re.sub(r"\b(\d+)d\b", r"\1 d", s)
    s = re.sub(r"\b(\d+)k\b", r"\1 k", s)
    s = re.sub(r"\b(\d+)hz\b", r"\1 hertz", s)

    # Replace hyphens and slashes with spaces before tech/number expansion.
    s = re.sub(r"[-_/]", " ", s)

    # Common tech / abbreviation equivalences.
    for pat_s, repl in _TECH_EQUIVS:
        s = re.sub(pat_s, repl, s)

    # Expand numbers (decimals and 0..9999 integers).
    s = _expand_numbers(s)

    # Strip remaining punctuation and split into tokens.
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return [tok for tok in s.split() if tok]


def _merge_compounds(a: list[str], b: list[str]) -> tuple[list[str], list[str]]:
    """Reconcile split/merged compound tokens (e.g., ['time', 'bar'] vs ['timebar'])."""
    b_set = set(b)
    out_a: list[str] = []
    i = 0
    while i < len(a):
        if i + 1 < len(a) and (a[i] + a[i + 1]) in b_set:
            out_a.append(a[i] + a[i + 1])
            i += 2
        else:
            out_a.append(a[i])
            i += 1

    a_set = set(out_a)
    out_b: list[str] = []
    j = 0
    while j < len(b):
        if j + 1 < len(b) and (b[j] + b[j + 1]) in a_set:
            out_b.append(b[j] + b[j + 1])
            j += 2
        else:
            out_b.append(b[j])
            j += 1
    return out_a, out_b


def _levenshtein(seq1: list[str] | str, seq2: list[str] | str) -> int:
    n, m = len(seq1), len(seq2)
    if n == 0:
        return m
    if m == 0:
        return n
    prev = list(range(m + 1))
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        s1 = seq1[i - 1]
        for j in range(1, m + 1):
            cost = 0 if s1 == seq2[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[m]


def evaluate_transcript(
    expected_text: str,
    transcript: str,
    equiv_pairs: list[tuple[str, str]] | None = None,
    max_wer: float = 0.08,
) -> dict[str, Any]:
    """Compare expected script text against a Whisper transcript and compute pass/fail."""
    ref = normalize_for_compare(expected_text, equiv_pairs=equiv_pairs)
    hyp = normalize_for_compare(transcript, equiv_pairs=equiv_pairs)
    ref, hyp = _merge_compounds(ref, hyp)

    edits = _levenshtein(ref, hyp)
    wer = edits / max(1, len(ref))

    hyp_set = set(hyp)
    missing: list[str] = []
    for word in ref:
        if len(word) < 4 or word in _STOPWORDS:
            continue
        if word in hyp_set:
            continue
        # Tolerate a 1-char typo/pluralization for longer content words (e.g. color/colour).
        if any(_levenshtein(word, h) <= 1 for h in hyp_set if abs(len(h) - len(word)) <= 1):
            continue
        if word not in missing:
            missing.append(word)

    passed = (wer <= max_wer) and (len(missing) == 0)
    return {
        "passed": passed,
        "wer": round(wer, 4),
        "edits": edits,
        "ref_words": len(ref),
        "missing_words": missing,
        "transcript": transcript.strip(),
        "expected": expected_text.strip(),
    }


def _init_whisper_worker(model_name: str, cpu_threads: int) -> None:
    global _WORKER_MODEL
    os.environ["OMP_NUM_THREADS"] = str(cpu_threads)
    from faster_whisper import WhisperModel

    _WORKER_MODEL = WhisperModel(
        model_name,
        device="cpu",
        compute_type="int8",
        cpu_threads=cpu_threads,
    )


def _load_audio_16k(wav_path: str) -> Any:
    """Load WAV directly into 16 kHz mono float32 numpy array (avoids PyAV version issues)."""
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(wav_path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000 and audio.size > 0:
        n_out = max(1, int(round(audio.size * (16000.0 / sr))))
        x_old = np.linspace(0.0, 1.0, audio.size, dtype=np.float64)
        x_new = np.linspace(0.0, 1.0, n_out, dtype=np.float64)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)
    return audio


def _transcribe_with_model(model: Any, wav_path: str, beam_size: int) -> str:
    audio_16k = _load_audio_16k(wav_path)
    segments, _info = model.transcribe(
        audio_16k,
        language="en",
        beam_size=beam_size,
        vad_filter=False,
        condition_on_previous_text=False,
    )
    return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()


def _pass1_worker(job: dict[str, Any]) -> dict[str, Any]:
    global _WORKER_MODEL
    if _WORKER_MODEL is None:
        raise RuntimeError("Whisper pass-1 worker model was not initialized")
    transcript = _transcribe_with_model(_WORKER_MODEL, job["wav_path"], beam_size=1)
    ev = evaluate_transcript(
        job["text"],
        transcript,
        equiv_pairs=job["equiv_pairs"],
        max_wer=job["max_wer"],
    )
    return {
        "id": job["id"],
        "cache_key": job["cache_key"],
        "pass_used": 1,
        "model": "base.en",
        **ev,
    }


def _verify_cache_key(audio_sha1: str, text: str, equiv_hash: str, max_wer: float) -> str:
    payload = {
        "v": 1,
        "audio_sha1": audio_sha1,
        "text": text,
        "equiv_hash": equiv_hash,
        "max_wer": round(float(max_wer), 4),
    }
    return hashlib.sha1(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _print_verify_table(rows: list[dict[str, Any]], stream: Any = None) -> None:
    out = stream or sys.stdout
    header = f"{'CUE':<12} {'PASS':<6} {'WER':>6} {'STATUS':<8} DETAILS"
    print(header, file=out)
    print("-" * len(header) + "------------------------------", file=out)
    for r in rows:
        tag = "CACHED" if r.get("cached") else f"P{r.get('pass_used', 1)}"
        status = "OK" if r["passed"] else "FAIL"
        details = ""
        if not r["passed"]:
            miss = f" missing={r['missing_words']}" if r.get("missing_words") else ""
            details = f"heard={r['transcript']!r}{miss}"
        print(f"{r['id']:<12} {tag:<6} {r['wer']:>6.3f} {status:<8} {details}", file=out)


def verify_project(
    project_dir: str | Path,
    workers: int | None = None,
    max_wer: float = 0.08,
    force: bool = False,
    strict: bool = True,
    print_table: bool = True,
) -> dict[str, Any]:
    """Run two-pass faster-whisper verification across all synthesized speech cues."""
    t0 = time.monotonic()
    root = Path(project_dir).resolve()
    script = parse_script(root / "SCRIPT.md")
    config = load_project_config(root, script=script)

    lines_dir = root / "build" / "audio" / "lines"
    verify_path = root / "build" / "audio" / "verify.json"

    # Detect silent backend cleanly from config or generated line metadata.
    if config["tts_backend"] == "silent":
        return {
            "skipped": True,
            "reason": "tts_backend is 'silent'",
            "passed": True,
            "total": len(script.speech_cues),
            "cached": 0,
            "pass1_count": 0,
            "pass2_count": 0,
            "failed": [],
            "elapsed_s": round(time.monotonic() - t0, 3),
        }

    # Check if synthesized line metadata indicates silent backend.
    if script.speech_cues:
        first_meta = lines_dir / f"{script.speech_cues[0].id}.json"
        if first_meta.is_file():
            try:
                m0 = json.loads(first_meta.read_text(encoding="utf-8"))
                if m0.get("backend") == "silent":
                    return {
                        "skipped": True,
                        "reason": "synthesized lines used silent backend",
                        "passed": True,
                        "total": len(script.speech_cues),
                        "cached": 0,
                        "pass1_count": 0,
                        "pass2_count": 0,
                        "failed": [],
                        "elapsed_s": round(time.monotonic() - t0, 3),
                    }
            except (OSError, json.JSONDecodeError):
                pass

    equiv_pairs = load_verify_equivs(root)
    equiv_hash = hashlib.sha1(
        json.dumps(equiv_pairs, ensure_ascii=True).encode("utf-8")
    ).hexdigest()

    cache: dict[str, dict[str, Any]] = {}
    if verify_path.is_file() and not force:
        try:
            cache = json.loads(verify_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cache = {}

    results: dict[str, dict[str, Any]] = {}
    pass1_jobs: list[dict[str, Any]] = []

    for cue in script.speech_cues:
        wav_path = lines_dir / f"{cue.id}.wav"
        meta_path = lines_dir / f"{cue.id}.json"
        if not wav_path.is_file():
            raise FileNotFoundError(
                f"Missing synthesized audio for cue {cue.id}: {wav_path} (run `explainervids tts` first)"
            )
        audio_sha1 = ""
        if meta_path.is_file():
            try:
                audio_sha1 = str(json.loads(meta_path.read_text(encoding="utf-8")).get("audio_sha1") or "")
            except (OSError, json.JSONDecodeError):
                audio_sha1 = ""
        if not audio_sha1:
            audio_sha1 = _sha1_file(wav_path)

        ckey = _verify_cache_key(audio_sha1, cue.text, equiv_hash, max_wer)
        prev = cache.get(cue.id)
        if not force and prev and prev.get("cache_key") == ckey and prev.get("passed"):
            entry = dict(prev)
            entry["cached"] = True
            results[cue.id] = entry
        else:
            pass1_jobs.append(
                {
                    "id": cue.id,
                    "wav_path": str(wav_path),
                    "text": cue.text,
                    "equiv_pairs": equiv_pairs,
                    "max_wer": max_wer,
                    "cache_key": ckey,
                }
            )

    # Pass 1: fast parallel base.en with beam_size=1.
    escalate_jobs: list[dict[str, Any]] = []
    if pass1_jobs:
        default_workers = min(os.cpu_count() or 4, 6)
        n_workers = max(1, min(workers or default_workers, len(pass1_jobs)))
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(
            max_workers=n_workers,
            mp_context=ctx,
            initializer=_init_whisper_worker,
            initargs=("base.en", 1),
        ) as pool:
            futs = {pool.submit(_pass1_worker, job): job for job in pass1_jobs}
            for fut in as_completed(futs):
                job = futs[fut]
                res = fut.result()
                res["cached"] = False
                if res["passed"]:
                    results[res["id"]] = res
                else:
                    results[res["id"]] = res
                    escalate_jobs.append(job)

    # Pass 2: accurate escalation with small.en + beam_size=5 ONLY for Pass 1 failures.
    if escalate_jobs:
        from faster_whisper import WhisperModel

        model_p2 = WhisperModel(
            "small.en",
            device="cpu",
            compute_type="int8",
            cpu_threads=4,
        )
        for job in escalate_jobs:
            transcript = _transcribe_with_model(model_p2, job["wav_path"], beam_size=5)
            ev = evaluate_transcript(
                job["text"],
                transcript,
                equiv_pairs=job["equiv_pairs"],
                max_wer=job["max_wer"],
            )
            results[job["id"]] = {
                "id": job["id"],
                "cache_key": job["cache_key"],
                "pass_used": 2,
                "model": "small.en",
                "cached": False,
                **ev,
            }

    # Persist updated verification cache.
    ordered = [results[cue.id] for cue in script.speech_cues]
    cache_to_save = {
        r["id"]: {k: v for k, v in r.items() if k != "cached"}
        for r in ordered
    }
    verify_path.parent.mkdir(parents=True, exist_ok=True)
    verify_path.write_text(json.dumps(cache_to_save, indent=2) + "\n", encoding="utf-8")

    if print_table and ordered:
        _print_verify_table(ordered)

    failed = [r for r in ordered if not r["passed"]]
    elapsed = time.monotonic() - t0
    summary = {
        "skipped": False,
        "passed": len(failed) == 0,
        "total": len(ordered),
        "cached": sum(1 for r in ordered if r.get("cached")),
        "pass1_count": len(pass1_jobs),
        "pass2_count": len(escalate_jobs),
        "failed": failed,
        "lines": ordered,
        "elapsed_s": round(elapsed, 3),
    }

    if strict and failed:
        lines_desc = "\n".join(
            f"  - {r['id']} (WER={r['wer']:.3f}, missing={r['missing_words']}): "
            f"expected={r['expected']!r} vs heard={r['transcript']!r}"
            for r in failed
        )
        raise RuntimeError(
            f"TTS verification failed on {len(failed)} of {len(ordered)} line(s):\n{lines_desc}"
        )

    return summary

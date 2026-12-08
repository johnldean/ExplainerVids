"""Model cache and downloader for Kokoro ONNX TTS models."""

from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

KOKORO_RELEASE_BASE = (
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
)
KOKORO_MODEL_FILE = "kokoro-v1.0.onnx"
KOKORO_VOICES_FILE = "voices-v1.0.bin"

# Minimum expected sizes in bytes to guard against truncated downloads.
_MIN_BYTES = {
    KOKORO_MODEL_FILE: 50_000_000,
    KOKORO_VOICES_FILE: 1_000_000,
}

_USER_AGENT = "explainervids/0.1"


def get_models_dir(cache_dir: str | Path | None = None) -> Path:
    """Return the directory where downloaded TTS models are cached."""
    if cache_dir is not None:
        return Path(cache_dir).expanduser()
    env_dir = os.environ.get("EXPLAINERVIDS_CACHE_DIR")
    base = Path(env_dir).expanduser() if env_dir else (Path.home() / ".cache" / "explainervids")
    return base / "models"


def model_url(filename: str) -> str:
    """Return the release download URL for a Kokoro model artifact."""
    return f"{KOKORO_RELEASE_BASE}/{filename}"


def check_model_urls(timeout: float = 10.0) -> dict[str, dict[str, object]]:
    """Check availability of Kokoro model download URLs via HEAD (with Range GET fallback)."""
    results: dict[str, dict[str, object]] = {}
    for fname in (KOKORO_MODEL_FILE, KOKORO_VOICES_FILE):
        url = model_url(fname)
        info: dict[str, object] = {
            "url": url,
            "ok": False,
            "status": None,
            "content_length": None,
            "error": None,
        }
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                info["status"] = resp.status
                cl = resp.headers.get("Content-Length")
                info["content_length"] = int(cl) if cl and cl.isdigit() else None
                info["ok"] = 200 <= resp.status < 300
        except urllib.error.HTTPError as exc:
            # Some hosts reject HEAD on signed asset URLs; fall back to a 1-byte Range GET.
            if exc.code in (403, 405):
                try:
                    req = urllib.request.Request(
                        url,
                        method="GET",
                        headers={"User-Agent": _USER_AGENT, "Range": "bytes=0-0"},
                    )
                    with urllib.request.urlopen(req, timeout=timeout) as resp:
                        info["status"] = resp.status
                        cr = resp.headers.get("Content-Range", "")
                        if "/" in cr and cr.rsplit("/", 1)[-1].isdigit():
                            info["content_length"] = int(cr.rsplit("/", 1)[-1])
                        info["ok"] = resp.status in (200, 206)
                except Exception as exc2:  # noqa: BLE001
                    info["error"] = str(exc2)
            else:
                info["status"] = exc.code
                info["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001
            info["error"] = str(exc)
        results[fname] = info
    return results


def _download_atomic(url: str, dest: Path, min_bytes: int = 1024, timeout: float = 60.0) -> Path:
    """Download a URL to dest atomically via a .part temporary file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.part.{os.getpid()}")
    is_tty = sys.stderr.isatty()
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})

    downloaded = 0
    total: int | None = None
    last_report = 0.0
    t0 = time.monotonic()

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            cl = resp.headers.get("Content-Length")
            if cl and cl.isdigit():
                total = int(cl)
            with part.open("wb") as fh:
                chunk_size = 1024 * 1024
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    fh.write(chunk)
                    downloaded += len(chunk)
                    now = time.monotonic()
                    if now - last_report >= 0.4:
                        last_report = now
                        _print_progress(dest.name, downloaded, total, is_tty)
        if total is not None and downloaded != total:
            raise IOError(
                f"Incomplete download for {dest.name}: got {downloaded} of {total} bytes"
            )
        if downloaded < min_bytes:
            raise IOError(
                f"Downloaded file {dest.name} is unexpectedly small ({downloaded} bytes)"
            )
        part.replace(dest)
        elapsed = time.monotonic() - t0
        mb = downloaded / (1024 * 1024)
        end_prefix = "\r" if is_tty else ""
        print(
            f"{end_prefix}[models] Ready {dest.name} ({mb:.1f} MB in {elapsed:.1f}s)",
            file=sys.stderr,
        )
        return dest
    except Exception:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _print_progress(name: str, downloaded: int, total: int | None, is_tty: bool) -> None:
    mb = downloaded / (1024 * 1024)
    if total:
        tot_mb = total / (1024 * 1024)
        pct = min(100.0, (downloaded / total) * 100.0)
        msg = f"[models] Downloading {name}: {mb:.1f} / {tot_mb:.1f} MB ({pct:.0f}%)"
    else:
        msg = f"[models] Downloading {name}: {mb:.1f} MB"
    if is_tty:
        print(f"\r{msg:<64}", end="", file=sys.stderr, flush=True)
    else:
        print(msg, file=sys.stderr, flush=True)


def ensure_kokoro_models(cache_dir: str | Path | None = None) -> tuple[Path, Path]:
    """Ensure Kokoro ONNX model and voices binary exist locally, downloading if needed.

    Returns:
        (model_path, voices_path)
    """
    models_dir = get_models_dir(cache_dir)
    model_path = models_dir / KOKORO_MODEL_FILE
    voices_path = models_dir / KOKORO_VOICES_FILE

    for path, fname in ((model_path, KOKORO_MODEL_FILE), (voices_path, KOKORO_VOICES_FILE)):
        min_sz = _MIN_BYTES[fname]
        if path.is_file() and path.stat().st_size >= min_sz:
            continue
        _download_atomic(model_url(fname), path, min_bytes=min_sz)

    return model_path, voices_path

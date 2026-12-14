"""Record what a scene actually reads while it renders, so its cache invalidates on exactly those inputs.

A scene's inputs are the Python modules it imports (project helpers such as `lib/` and the engine's drawing
code) and the data files it opens (JSON, images, arrays). Files opened through Python `open()` are caught by an
audit hook; Skia's own file loaders are wrapped; anything else can be declared with `note_dependency(path)`.
"""

from __future__ import annotations

import hashlib
import json
import os
import site
import sys
import sysconfig
from pathlib import Path
from typing import Any

_ACTIVE: set[str] | None = None
_INSTALLED = False

# Engine modules that never touch a scene's pixels: editing them must not invalidate rendered scenes.
# The top bar is drawn at composite time and keyed separately, so its code is skipped here too.
_ENGINE_SKIP = (
    "explainervids.audio",
    "explainervids.render",
    "explainervids.cli",
    "explainervids.script",
    "explainervids.core.deps",
    "explainervids.core.timebar",
    "explainervids.core.verify_layout",
)


def note_dependency(path: str | os.PathLike[str]) -> None:
    """Declare that the scene being rendered depends on `path` (for loaders Python's `open()` does not see)."""
    if _ACTIVE is not None:
        _ACTIVE.add(os.path.abspath(os.fspath(path)))


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if _ACTIVE is None or event != "open":
        return
    path, mode, flags = args
    if isinstance(path, int) or path is None:
        return
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    if mode is not None:
        if any(c in str(mode) for c in "wax+"):
            return
    elif isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR):
        return
    _ACTIVE.add(os.path.abspath(str(path)))


def _wrap_loader(owner: Any, name: str) -> None:
    orig = getattr(owner, name, None)
    if orig is None or getattr(orig, "_explainervids_wrapped", False):
        return

    def wrapped(path: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(path, (str, os.PathLike)):
            note_dependency(path)
        return orig(path, *args, **kwargs)

    wrapped._explainervids_wrapped = True  # type: ignore[attr-defined]
    try:
        setattr(owner, name, staticmethod(wrapped))
    except (AttributeError, TypeError):
        pass


def install() -> None:
    """Install the audit hook and Skia loader wrappers once per process (idle until `begin()`)."""
    global _INSTALLED
    if _INSTALLED:
        return
    sys.addaudithook(_audit)
    import skia

    _wrap_loader(skia.Image, "open")
    _wrap_loader(skia.Data, "MakeFromFileName")
    _wrap_loader(skia.Typeface, "MakeFromFile")
    _INSTALLED = True


def purge_project_modules(project_dir: str | Path) -> None:
    """Drop already-imported modules that live in the project, so the next scene re-imports (and records) them."""
    root = str(Path(project_dir).resolve()) + os.sep
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        # Namespace packages (a `lib/` without __init__.py) have no file but keep submodules as attributes,
        # so `from lib import x` would reuse a stale module without importing (or recording) it.
        paths = [f] if f else list(getattr(mod, "__path__", None) or [])
        if any(os.path.abspath(str(p)).startswith(root) for p in paths):
            del sys.modules[name]


def begin() -> None:
    global _ACTIVE
    install()
    _ACTIVE = set()


def _excluded_prefixes(project_dir: Path) -> tuple[str, ...]:
    from explainervids.theme import get_fonts_dir

    roots = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        p = sysconfig.get_paths().get(key)
        if p:
            roots.add(p)
    try:
        roots.update(site.getsitepackages())
    except AttributeError:
        pass
    roots.update(
        {
            "/proc",
            "/sys",
            "/dev",
            "/usr",
            "/etc",
            str(get_fonts_dir()),
            str(project_dir / "build" / "video"),
            str(project_dir / "build" / "timeline.json"),
        }
    )
    return tuple(os.path.abspath(r) + os.sep for r in roots) + (os.path.abspath(project_dir / "build" / "timeline.json"),)


def end(project_dir: str | Path) -> list[str]:
    """Stop recording and return the sorted list of files the scene depended on."""
    global _ACTIVE
    root = Path(project_dir).resolve()
    seen = _ACTIVE or set()
    _ACTIVE = None
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if not f:
            continue
        if name.startswith("explainervids"):
            if name.startswith(_ENGINE_SKIP):
                continue
            seen.add(os.path.abspath(f))
        else:
            seen.add(os.path.abspath(f))
    excl = _excluded_prefixes(root)
    engine_dir = os.path.abspath(Path(__file__).resolve().parent.parent) + os.sep
    out = []
    for p in seen:
        if p.endswith(".pyc"):
            continue
        if not p.startswith(engine_dir) and (p.startswith(excl) or p in excl):
            continue
        if os.path.isfile(p):
            out.append(p)
    return sorted(out)


class FileHasher:
    """Content hashes memoized on (size, mtime) in a small JSON file, so large data files are read once."""

    def __init__(self, cache_path: Path | None = None) -> None:
        self.cache_path = cache_path
        self.memo: dict[str, list[Any]] = {}
        self.dirty = False
        if cache_path is not None and cache_path.is_file():
            try:
                self.memo = json.loads(cache_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self.memo = {}

    def sha(self, path: str) -> str | None:
        try:
            st = os.stat(path)
        except OSError:
            return None
        hit = self.memo.get(path)
        if hit and hit[0] == st.st_size and hit[1] == st.st_mtime_ns:
            return str(hit[2])
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        digest = h.hexdigest()
        self.memo[path] = [st.st_size, st.st_mtime_ns, digest]
        self.dirty = True
        return digest

    def save(self) -> None:
        if self.cache_path is None or not self.dirty:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_name(f".{self.cache_path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.memo), encoding="utf-8")
        tmp.replace(self.cache_path)
        self.dirty = False

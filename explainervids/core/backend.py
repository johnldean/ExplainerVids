"""GPU (EGL + Skia Ganesh) and zero-copy CPU raster render backends."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image
import skia

from explainervids.theme import HEIGHT, WIDTH

BackendMode = Literal["auto", "gpu", "cpu"]


class RenderBackend:
    """Manages a Skia rendering surface on GPU (EGL) or CPU with zero-copy RGBA readout."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT, mode: BackendMode = "auto") -> None:
        if mode not in ("auto", "gpu", "cpu"):
            raise ValueError(f"Unsupported backend mode: {mode!r} (expected 'auto', 'gpu', or 'cpu')")
        self.width = int(width)
        self.height = int(height)
        self.requested_mode = mode
        self.active_mode: Literal["gpu", "cpu"] = "cpu"
        self.gpu_renderer: str | None = None

        self._gl_ctx = None
        self._gl_interface = None
        self._gr_ctx = None
        self._surface: skia.Surface | None = None
        self._closed = False

        # Pre-allocated contiguous RGBA buffer for zero per-frame allocations.
        self._rgba_buf = np.zeros((self.height, self.width, 4), dtype=np.uint8)
        self._rgba_info = skia.ImageInfo.Make(
            self.width,
            self.height,
            skia.ColorType.kRGBA_8888_ColorType,
            skia.AlphaType.kPremul_AlphaType,
        )

        if mode in ("auto", "gpu"):
            try:
                self._init_gpu()
                return
            except Exception as exc:
                self._release_gpu()
                if mode == "gpu":
                    raise RuntimeError(f"Failed to initialize GPU (EGL) render backend: {exc}") from exc

        self._init_cpu()

    def _init_gpu(self) -> None:
        import moderngl

        gl_ctx = moderngl.create_standalone_context(backend="egl")
        self._gl_ctx = gl_ctx
        self.gpu_renderer = str(gl_ctx.info.get("GL_RENDERER", "")) or None

        iface = skia.GrGLInterface.MakeEGL()
        if iface is None:
            raise RuntimeError("skia.GrGLInterface.MakeEGL() returned None")
        self._gl_interface = iface

        gr_ctx = skia.GrDirectContext.MakeGL(iface)
        if gr_ctx is None:
            raise RuntimeError("skia.GrDirectContext.MakeGL() returned None")
        self._gr_ctx = gr_ctx
        # Skia's 256 MB default re-uploads large map and data textures every frame; the budget is a ceiling, not a cost.
        gr_ctx.setResourceCacheLimit(int(os.environ.get("EXPLAINERVIDS_GPU_CACHE_MB", "2048")) * 1024 * 1024)

        surf_info = skia.ImageInfo.MakeN32Premul(self.width, self.height)
        surface = skia.Surface.MakeRenderTarget(gr_ctx, skia.Budgeted.kNo, surf_info)
        if surface is None:
            raise RuntimeError("skia.Surface.MakeRenderTarget() returned None")

        self._surface = surface
        self.active_mode = "gpu"

    def _init_cpu(self) -> None:
        surface = skia.Surface.MakeRasterDirect(self._rgba_info, self._rgba_buf)
        if surface is None:
            raise RuntimeError("skia.Surface.MakeRasterDirect() returned None")
        self._surface = surface
        self.active_mode = "cpu"
        self.gpu_renderer = None

    @property
    def canvas(self) -> skia.Canvas:
        if self._closed or self._surface is None:
            raise RuntimeError("RenderBackend is closed")
        return self._surface.getCanvas()

    def rgba_bytes(self) -> memoryview:
        """Flush rendering and return a zero-copy memoryview of true RGBA8888 bytes."""
        if self._closed or self._surface is None:
            raise RuntimeError("RenderBackend is closed")
        if self.active_mode == "gpu":
            self._gr_ctx.flushAndSubmit()
            ok = self._surface.readPixels(
                self._rgba_info,
                self._rgba_buf,
                self.width * 4,
                0,
                0,
            )
            if not ok:
                raise RuntimeError("Failed to read RGBA pixels from GPU surface")
        return memoryview(self._rgba_buf)

    def rgba_array(self) -> np.ndarray:
        """Flush rendering and return the internal (H, W, 4) uint8 RGBA numpy array."""
        self.rgba_bytes()
        return self._rgba_buf

    def save_png(self, path: str | Path) -> Path:
        """Write current surface contents to a PNG file in verified RGBA channel order."""
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        arr = self.rgba_array()
        # Unpremultiply only if semi-transparent pixels are present.
        alpha = arr[..., 3]
        if int(alpha.min()) < 255:
            out_arr = arr.copy()
            mask = (alpha > 0) & (alpha < 255)
            if np.any(mask):
                a_f = alpha[mask].astype(np.float32) / 255.0
                rgb = out_arr[..., :3][mask].astype(np.float32) / a_f[:, None]
                out_arr[..., :3][mask] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
            img = Image.fromarray(out_arr, mode="RGBA")
        else:
            img = Image.fromarray(arr, mode="RGBA")
        img.save(out)
        return out

    def _release_gpu(self) -> None:
        self._surface = None
        if self._gr_ctx is not None:
            try:
                self._gr_ctx.releaseResourcesAndAbandonContext()
            except Exception:
                pass
            self._gr_ctx = None
        self._gl_interface = None
        if self._gl_ctx is not None:
            try:
                self._gl_ctx.release()
            except Exception:
                pass
            self._gl_ctx = None

    def close(self) -> None:
        """Release GPU/Skia resources cleanly."""
        if self._closed:
            return
        self._closed = True
        self._release_gpu()

    def __enter__(self) -> RenderBackend:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def probe_backend() -> dict:
    """Check GPU availability, GL renderer string, and installed Skia version."""
    skia_ver = str(getattr(skia, "__version__", "unknown"))
    backend: RenderBackend | None = None
    try:
        backend = RenderBackend(width=64, height=64, mode="auto")
        return {
            "gpu_available": backend.active_mode == "gpu",
            "gpu_renderer": backend.gpu_renderer,
            "skia_version": skia_ver,
        }
    except Exception:
        return {
            "gpu_available": False,
            "gpu_renderer": None,
            "skia_version": skia_ver,
        }
    finally:
        if backend is not None:
            backend.close()

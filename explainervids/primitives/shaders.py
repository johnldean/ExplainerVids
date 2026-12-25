"""GPU-accelerated SkSL RuntimeEffect shaders for ExplainerVids."""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterator

import numpy as np
import skia

from explainervids.core.easing import clamp
from explainervids.core.layout import Rect
from explainervids.theme import DEFAULT_THEME, HEIGHT, WIDTH, Theme, parse_hex

SKIP_SHADERS: bool = False


@contextmanager
def suppress_shaders() -> Iterator[None]:
    """Skip pixel-shader rasterization during bounding-box layout verification."""
    global SKIP_SHADERS
    prev = SKIP_SHADERS
    SKIP_SHADERS = True
    try:
        yield
    finally:
        SKIP_SHADERS = prev


def _color_to_rgb_vec3(color: str | int | tuple[float, float, float]) -> list[float]:
    if isinstance(color, tuple) and len(color) == 3 and all(isinstance(v, float) and v <= 1.0 for v in color):
        return [float(color[0]), float(color[1]), float(color[2])]
    c = parse_hex(color, 1.0)
    return [
        skia.ColorGetR(c) / 255.0,
        skia.ColorGetG(c) / 255.0,
        skia.ColorGetB(c) / 255.0,
    ]


@lru_cache(maxsize=64)
def _compile_effect(sksl: str) -> skia.RuntimeEffect:
    effect = skia.RuntimeEffect.MakeForShader(sksl)
    if effect is None:
        raise ValueError("Failed to compile SkSL RuntimeEffect")
    return effect


def data_texture(arr: np.ndarray) -> skia.Image:
    """An image holding raw data for shaders, from an (H, W) or (H, W, 1 to 4) array: uint8 (read back as 0..1), or
    float already scaled to 0..1 (stored with 16 bits per channel; values outside are clipped, NaN becomes 0).
    Channels arrive in order in `.rgba`; unused ones read 0. Scale real units yourself and undo it in the SkSL,
    because Skia clamps half-float images to 0..1. Keep and reuse the returned image: it is uploaded to the GPU once."""
    a = np.asarray(arr)
    a = a[..., None] if a.ndim == 2 else a
    if a.ndim != 3 or not 1 <= a.shape[2] <= 4:
        raise ValueError(f"data_texture needs (H, W) or (H, W, 1..4), got {np.shape(arr)}")
    if a.dtype == np.uint8:
        kind = skia.ColorType.kRGBA_8888_ColorType
    elif a.dtype.kind == "f":
        a = np.round(np.clip(np.nan_to_num(a, nan=0.0), 0.0, 1.0) * 65535.0).astype(np.uint16)
        kind = skia.ColorType.kR16G16B16A16_unorm_ColorType
    else:
        raise ValueError(f"data_texture needs uint8 or float data, got {a.dtype}")
    if a.shape[2] < 4:
        full = np.zeros((*a.shape[:2], 4), a.dtype)
        full[..., : a.shape[2]] = a
        a = full
    # Image.MakeRasterData does not keep its Data alive in skia-python 144; fromarray(copy=True) owns the pixels.
    return skia.Image.fromarray(np.ascontiguousarray(a), colorType=kind, copy=True)


def texture_shader(
    image: skia.Image, smooth: bool = True, mipmaps: bool = False, repeat_x: bool = False
) -> skia.Shader:
    """Child shader for `ShaderLayer(children=...)`. In SkSL declare `uniform shader name;` and read it with
    `name.eval(p)`, p in texels (texel centres at .5). Values come back unmodified (no colour management or
    premultiplication). `mipmaps` avoids shimmer when a large texture is drawn small."""
    sampling = skia.SamplingOptions(
        skia.FilterMode.kLinear if smooth else skia.FilterMode.kNearest,
        skia.MipmapMode.kLinear if mipmaps else skia.MipmapMode.kNone,
    )
    tx = skia.TileMode.kRepeat if repeat_x else skia.TileMode.kClamp
    return image.makeRawShader(tx, skia.TileMode.kClamp, sampling)


class ShaderLayer:
    """Compiled SkSL shader with convenient uniform binding and canvas drawing.

    Shaders can read images and data arrays: declare `uniform shader name;` in the SkSL and pass
    `children={"name": texture_shader(data_texture(array))}` to `draw`.
    """

    def __init__(self, sksl: str, defaults: dict[str, Any] | None = None) -> None:
        self.sksl = sksl
        self.effect = _compile_effect(sksl)
        self.defaults: dict[str, Any] = dict(defaults or {})
        self._uniform_names: set[str] = {u.name for u in self.effect.uniforms()}
        self._child_names: set[str] = {c.name for c in self.effect.children()}

    def make_shader(
        self,
        rect: Rect | tuple[float, float, float, float] | None = None,
        t: float | None = None,
        children: dict[str, skia.Shader] | None = None,
        **uniforms: Any,
    ) -> skia.Shader:
        """Bind uniforms and child shaders and return a `skia.Shader`."""
        if rect is None:
            rx, ry, rw, rh = 0.0, 0.0, float(WIDTH), float(HEIGHT)
        elif isinstance(rect, Rect):
            rx, ry, rw, rh = float(rect.x), float(rect.y), float(rect.w), float(rect.h)
        else:
            rx, ry, rw, rh = (float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3]))

        merged: dict[str, Any] = dict(self.defaults)
        if "u_res" in self._uniform_names and "u_res" not in merged:
            merged["u_res"] = [rw, rh]
        if "u_origin" in self._uniform_names and "u_origin" not in merged:
            merged["u_origin"] = [rx, ry]
        if t is not None and "u_time" in self._uniform_names:
            merged["u_time"] = float(t)
        merged.update(uniforms)

        builder = skia.RuntimeShaderBuilder(self.effect)
        for name in self._uniform_names:
            if name not in merged:
                continue
            val = merged[name]
            if isinstance(val, (int, float)):
                builder.setUniform(name, float(val))
            elif isinstance(val, str):
                builder.setUniform(name, _color_to_rgb_vec3(val))
            else:
                builder.setUniform(name, [float(v) for v in val])
        given = children or {}
        if missing := self._child_names - set(given):
            raise ValueError(f"Shader needs children {sorted(missing)}")
        for name in self._child_names:
            builder.setChild(name, given[name])
        return builder.makeShader()

    def draw(
        self,
        canvas: skia.Canvas,
        rect: Rect | tuple[float, float, float, float] | None = None,
        t: float | None = None,
        alpha: float = 1.0,
        blend_mode: skia.BlendMode | None = None,
        radius: float = 0.0,
        children: dict[str, skia.Shader] | None = None,
        **uniforms: Any,
    ) -> None:
        """Render the shader across `rect` (or the full frame when `rect` is None)."""
        if SKIP_SHADERS:
            return
        a = clamp(alpha)
        if a <= 0.001:
            return
        if rect is None:
            r = Rect(0.0, 0.0, float(WIDTH), float(HEIGHT))
        elif isinstance(rect, Rect):
            r = rect
        else:
            r = Rect(float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3]))

        shader = self.make_shader(rect=r, t=t, children=children, **uniforms)
        # Not paint.setShader(): skia-python 144 deep-copies the shader there, images included (35 ms per 3000 px texture).
        paint = skia.Paint(AntiAlias=True, Shader=shader)
        paint.setAlphaf(a)
        if blend_mode is not None:
            paint.setBlendMode(blend_mode)
        if radius > 0.0:
            canvas.drawRoundRect(r.to_skia(), radius, radius, paint)
        else:
            canvas.drawRect(r.to_skia(), paint)


_AMBIENT_GRID_SKSL = """
uniform float2 u_origin;
uniform float2 u_res;
uniform float u_time;
uniform float u_spacing;
uniform float u_intensity;
uniform float3 u_color;
uniform float3 u_accent;

half4 main(float2 fragCoord) {
    float2 p = fragCoord - u_origin;
    float2 uv = p / max(u_res, float2(1.0));
    float2 center = float2(0.5, 0.45);
    float2 d = (uv - center) * float2(u_res.x / max(u_res.y, 1.0), 1.0);
    float rad = length(d);

    float sp = max(16.0, u_spacing);
    float2 cell = fract(p / sp);
    float2 dist_edge = min(cell, 1.0 - cell) * sp;
    float line = 1.0 - smoothstep(0.0, 1.35, min(dist_edge.x, dist_edge.y));

    float2 node_d = min(cell, 1.0 - cell) * sp;
    float node = 1.0 - smoothstep(1.5, 4.2, length(node_d));

    float wave = 0.5 + 0.5 * sin(rad * 7.5 - u_time * 1.45);
    float falloff = exp(-rad * rad * 1.85);

    float3 col = mix(u_color, u_accent, wave * 0.65);
    float a = (line * 0.22 + node * (0.35 + 0.45 * wave)) * falloff * u_intensity;
    a = clamp(a, 0.0, 1.0);
    return half4(col * a, a);
}
"""

_WAVE_FIELD_SKSL = """
uniform float2 u_origin;
uniform float2 u_res;
uniform float u_time;
uniform float u_freq;
uniform float u_intensity;
uniform float3 u_color_a;
uniform float3 u_color_b;

half4 main(float2 fragCoord) {
    float2 p = fragCoord - u_origin;
    float2 uv = p / max(u_res, float2(1.0));
    float2 q = (uv - 0.5) * float2(u_res.x / max(u_res.y, 1.0), 1.0);

    float f = max(1.0, u_freq);
    float d1 = length(q - float2(-0.32, 0.06));
    float d2 = length(q - float2(0.32, -0.06));
    float w1 = sin(d1 * f * 6.28318 - u_time * 2.1);
    float w2 = sin(d2 * f * 6.28318 - u_time * 1.7 + 1.1);
    float field = 0.5 * (w1 + w2);

    float crest = smoothstep(0.55, 0.98, abs(field));
    float glow = 0.5 + 0.5 * field;
    float vig = exp(-dot(q, q) * 1.35);

    float3 col = mix(u_color_a, u_color_b, glow);
    float a = (0.14 * glow + 0.48 * crest) * vig * u_intensity;
    a = clamp(a, 0.0, 1.0);
    return half4(col * a, a);
}
"""

_FLOW_FIELD_SKSL = """
uniform float2 u_origin;
uniform float2 u_res;
uniform float u_time;
uniform float u_scale;
uniform float u_intensity;
uniform float3 u_color_a;
uniform float3 u_color_b;

half4 main(float2 fragCoord) {
    float2 p = fragCoord - u_origin;
    float2 uv = p / max(u_res, float2(1.0));
    float2 q = (uv - 0.5) * float2(u_res.x / max(u_res.y, 1.0), 1.0) * max(0.5, u_scale);

    float t = u_time * 0.55;
    float v = 0.0;
    float2 pos = q;
    for (int i = 0; i < 3; i++) {
        float fi = float(i + 1);
        pos += float2(
            0.28 * sin(pos.y * 2.4 * fi + t * fi),
            0.28 * cos(pos.x * 2.4 * fi - t * 0.85 * fi)
        );
        v += sin(pos.x * 3.1 + pos.y * 2.2 - t);
    }
    v = v / 3.0;
    float ribbon = exp(-abs(v) * 6.5);
    float wash = 0.5 + 0.5 * v;
    float edge = smoothstep(0.0, 0.12, uv.x) * smoothstep(1.0, 0.88, uv.x)
               * smoothstep(0.0, 0.14, uv.y) * smoothstep(1.0, 0.86, uv.y);

    float3 col = mix(u_color_a, u_color_b, wash);
    float a = (0.12 * wash + 0.62 * ribbon) * edge * u_intensity;
    a = clamp(a, 0.0, 1.0);
    return half4(col * a, a);
}
"""

_RADIAL_GLOW_SKSL = """
uniform float2 u_origin;
uniform float2 u_res;
uniform float u_time;
uniform float2 u_center;
uniform float u_radius;
uniform float u_intensity;
uniform float3 u_color_a;
uniform float3 u_color_b;

half4 main(float2 fragCoord) {
    float2 p = fragCoord - u_origin;
    float2 uv = p / max(u_res, float2(1.0));
    float aspect = u_res.x / max(u_res.y, 1.0);
    float2 d = (uv - u_center) * float2(aspect, 1.0);
    float r = length(d) / max(0.05, u_radius);

    float ang = atan(d.y, d.x);
    float aurora = 0.5 + 0.5 * sin(ang * 2.0 + u_time * 0.9 + r * 2.0);
    float core = exp(-r * r * 2.4);
    float halo = exp(-r * 1.65) * 0.45;

    float3 col = mix(u_color_a, u_color_b, aurora);
    float a = clamp((core + halo) * u_intensity, 0.0, 1.0);
    return half4(col * a, a);
}
"""


def ambient_grid_shader(
    color: str | int | None = None,
    accent: str | int | None = None,
    spacing: float = 64.0,
    intensity: float = 0.75,
    theme: Theme = DEFAULT_THEME,
) -> ShaderLayer:
    """Create an animated subtle dark coordinate grid shader with traveling intersection pulses."""
    return ShaderLayer(
        _AMBIENT_GRID_SKSL,
        defaults={
            "u_time": 0.0,
            "u_spacing": float(spacing),
            "u_intensity": float(intensity),
            "u_color": _color_to_rgb_vec3(color if color is not None else theme.blue),
            "u_accent": _color_to_rgb_vec3(accent if accent is not None else theme.cyan),
        },
    )


def wave_field_shader(
    color_a: str | int | None = None,
    color_b: str | int | None = None,
    freq: float = 3.2,
    intensity: float = 0.65,
    theme: Theme = DEFAULT_THEME,
) -> ShaderLayer:
    """Create a two-source interference wave field shader."""
    return ShaderLayer(
        _WAVE_FIELD_SKSL,
        defaults={
            "u_time": 0.0,
            "u_freq": float(freq),
            "u_intensity": float(intensity),
            "u_color_a": _color_to_rgb_vec3(color_a if color_a is not None else theme.blue),
            "u_color_b": _color_to_rgb_vec3(color_b if color_b is not None else theme.teal),
        },
    )


def flow_field_shader(
    color_a: str | int | None = None,
    color_b: str | int | None = None,
    scale: float = 1.6,
    intensity: float = 0.55,
    theme: Theme = DEFAULT_THEME,
) -> ShaderLayer:
    """Create a silky animated fluid streamline shader."""
    return ShaderLayer(
        _FLOW_FIELD_SKSL,
        defaults={
            "u_time": 0.0,
            "u_scale": float(scale),
            "u_intensity": float(intensity),
            "u_color_a": _color_to_rgb_vec3(color_a if color_a is not None else theme.purple),
            "u_color_b": _color_to_rgb_vec3(color_b if color_b is not None else theme.cyan),
        },
    )


def radial_glow_shader(
    color_a: str | int | None = None,
    color_b: str | int | None = None,
    center: tuple[float, float] = (0.5, 0.5),
    radius: float = 0.45,
    intensity: float = 0.55,
    theme: Theme = DEFAULT_THEME,
) -> ShaderLayer:
    """Create a multi-lobe aurora radial spotlight shader."""
    return ShaderLayer(
        _RADIAL_GLOW_SKSL,
        defaults={
            "u_time": 0.0,
            "u_center": [float(center[0]), float(center[1])],
            "u_radius": float(radius),
            "u_intensity": float(intensity),
            "u_color_a": _color_to_rgb_vec3(color_a if color_a is not None else theme.blue),
            "u_color_b": _color_to_rgb_vec3(color_b if color_b is not None else theme.purple),
        },
    )

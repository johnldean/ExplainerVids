"""ShaderLayer child textures: raw data arrays reach SkSL unmodified on both backends."""

from __future__ import annotations

import time

import numpy as np
import pytest

from explainervids.core.backend import RenderBackend
from explainervids.primitives import ShaderLayer, data_texture, texture_shader

SKSL = """
uniform shader field;
half4 main(float2 p) {
    float4 v = field.eval(p);
    return half4(v.r, v.g, v.b, 1.0);
}
"""


@pytest.mark.parametrize("mode", ["cpu", "auto"])
@pytest.mark.parametrize("kind", ["float", "uint8"])
def test_texture_values_reach_shader(mode: str, kind: str) -> None:
    a = np.zeros((40, 60, 3), np.float32)
    a[:, :30, 0], a[:, 30:, 0] = 0.25, 1.0
    a[:20, :, 1] = 0.5
    arr = a if kind == "float" else np.round(a * 255).astype(np.uint8)
    img = data_texture(arr)
    del arr
    layer = ShaderLayer(SKSL)
    with RenderBackend(60, 40, mode=mode) as be:
        be.canvas.clear(0xFF0000FF)
        layer.draw(be.canvas, (0, 0, 60, 40), children={"field": texture_shader(img, mipmaps=True)})
        px = be.rgba_array().astype(int)
    assert abs(px[10, 10, 0] - 64) <= 1 and px[10, 50, 0] == 255
    assert abs(px[10, 10, 1] - 128) <= 1 and px[30, 10, 1] == 0 and px[10, 10, 2] == 0


def test_missing_child_and_bad_arrays_raise() -> None:
    with pytest.raises(ValueError, match="field"):
        ShaderLayer(SKSL).make_shader()
    with pytest.raises(ValueError):
        data_texture(np.zeros((4, 4, 5), np.uint8))


def test_large_texture_is_not_copied_per_draw() -> None:
    child = texture_shader(data_texture(np.zeros((3000, 3000, 4), np.uint8)))
    layer = ShaderLayer(SKSL)
    with RenderBackend(64, 64, mode="cpu") as be:
        t0 = time.perf_counter()
        for _ in range(20):
            layer.draw(be.canvas, (0, 0, 64, 64), children={"field": child})
        # Copying the 36 MB texture takes about 150 ms per draw; drawing 64 x 64 px takes a few ms.
        assert time.perf_counter() - t0 < 1.0

"""Map primitives: a true-aspect lon/lat view, GeoJSON basemap layers, shaded relief, places, and a scale bar.

Data comes from the project (GeoJSON clipped from Natural Earth or similar, a DEM as a NumPy array); these
functions only draw it. A typical map:

    mv = MapView(Rect(96, 120, 1100, 780), lon0=-124, lon1=-118, lat0=36.5, lat1=40.5)
    layers = load_geojson(ROOT / "data/basemap_route.geojson")      # FeatureCollection, or {"land": [...], ...}
    relief = load_relief(ROOT / "assets/relief_route.png", extent)    # or hillshade(z, extent) from a DEM array
    draw_basemap(canvas, mv, land=layers["land"], lakes=layers["lakes"], borders=layers["borders"], relief=relief)
    draw_place(canvas, mv, -122.25, 37.51, "KSQL", marker="airport")
    draw_scale_bar(canvas, mv, 20, x=140, y=840, unit="NM")
"""

from __future__ import annotations

import json
import math
import os
from functools import lru_cache
from typing import Any, Iterable

import numpy as np
import skia

from explainervids.core.deps import note_dependency
from explainervids.core.easing import clamp
from explainervids.core.layout import BBoxCollector, Rect
from explainervids.primitives.annotate import draw_label, load_image
from explainervids.theme import DEFAULT_THEME, Theme, make_font, parse_hex

_SAMPLING = skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)
_KM_PER_DEG = 111.32
_UNITS = {"NM": 1.852, "km": 1.0, "mi": 1.609344}


def map_colors(theme: Theme = DEFAULT_THEME) -> dict[str, str]:
    """Default water, land, lake, coast and border colors for the theme (dark navy water, olive land)."""
    if theme.is_dark:
        return {"water": "#0A2233", "land": "#2A2E2A", "coast": "#9FB4C3", "border": "#6A675F"}
    return {"water": "#C9DDE8", "land": "#ECE8DD", "coast": "#5E7C8F", "border": "#9A958A"}


class MapView:
    """Equirectangular map of a lon/lat box fitted into a screen rect, x scaled by cos(mid latitude), so
    shapes and distances look true at regional scale. The box is centred and kept at true aspect."""

    def __init__(self, rect: Rect, lon0: float, lon1: float, lat0: float, lat1: float) -> None:
        self.rect = rect
        self.box = (lon0, lon1, lat0, lat1)
        self.lat_mid = (lat0 + lat1) / 2
        self.k = math.cos(math.radians(self.lat_mid))
        self.s = min(rect.w / ((lon1 - lon0) * self.k), rect.h / (lat1 - lat0))
        self.cx, self.cy = (lon0 + lon1) / 2, (lat0 + lat1) / 2

    def xy(self, lon: float, lat: float) -> tuple[float, float]:
        return (self.rect.cx + (lon - self.cx) * self.k * self.s, self.rect.cy - (lat - self.cy) * self.s)

    def lonlat(self, x: float, y: float) -> tuple[float, float]:
        return (self.cx + (x - self.rect.cx) / (self.k * self.s), self.cy - (y - self.rect.cy) / self.s)

    def px_per_km(self) -> float:
        return self.s / _KM_PER_DEG

    def px_per_nm(self) -> float:
        return self.s / 60.0

    def contains(self, lon: float, lat: float, margin: float = 0.0) -> bool:
        x, y = self.xy(lon, lat)
        r = self.rect
        return r.x + margin <= x <= r.x + r.w - margin and r.y + margin <= y <= r.y + r.h - margin

    def path(self, coords: Iterable[Iterable[float]], close: bool = True) -> skia.Path:
        p = skia.Path()
        for i, c in enumerate(coords):
            x, y = self.xy(float(c[0]), float(c[1]))
            if i == 0:
                p.moveTo(x, y)
            else:
                p.lineTo(x, y)
        if close:
            p.close()
        return p


@lru_cache(maxsize=16)
def _geojson(path: str, mtime_ns: int) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_geojson(path: str | os.PathLike[str]) -> Any:
    """Parse a GeoJSON (or any JSON) file once per process; recorded as a scene input."""
    p = os.path.abspath(os.fspath(path))
    note_dependency(p)
    return _geojson(p, os.stat(p).st_mtime_ns)


def _geometries(items: Any) -> list[dict[str, Any]]:
    """Accept a FeatureCollection, a Feature, a geometry, or a list of any of those."""
    if items is None:
        return []
    if isinstance(items, dict):
        t = items.get("type")
        if t == "FeatureCollection":
            return _geometries(items.get("features", []))
        if t == "Feature":
            return _geometries(items.get("geometry"))
        if t == "GeometryCollection":
            return _geometries(items.get("geometries", []))
        return [items] if t else []
    out: list[dict[str, Any]] = []
    for it in items:
        out.extend(_geometries(it))
    return out


def _rings(items: Any) -> list[list[list[float]]]:
    out: list[list[list[float]]] = []
    for g in _geometries(items):
        if g["type"] == "Polygon":
            out.extend(g["coordinates"])
        elif g["type"] == "MultiPolygon":
            for poly in g["coordinates"]:
                out.extend(poly)
    return out


def _lines(items: Any) -> list[list[list[float]]]:
    out: list[list[list[float]]] = []
    for g in _geometries(items):
        if g["type"] == "LineString":
            out.append(g["coordinates"])
        elif g["type"] == "MultiLineString":
            out.extend(g["coordinates"])
        elif g["type"] in ("Polygon", "MultiPolygon"):
            out.extend(_rings(g))
    return out


def area_path(mv: MapView, items: Any) -> skia.Path:
    """One even-odd path of every polygon ring in `items` (holes cut out)."""
    p = skia.Path()
    for ring in _rings(items):
        p.addPath(mv.path(ring))
    p.setFillType(skia.PathFillType.kEvenOdd)
    return p


def line_path(mv: MapView, items: Any) -> skia.Path:
    p = skia.Path()
    for ln in _lines(items):
        p.addPath(mv.path(ln, close=False))
    return p


def hillshade(
    z: np.ndarray,
    extent: tuple[float, float, float, float],
    water: np.ndarray | None = None,
    z_top: float | None = None,
    low: str = "#343E38",
    high: str = "#968A76",
    water_color: str = "#0A2233",
    coast: str | None = "#C8D6E2",
    azimuth: float = 315.0,
    altitude: float = 42.0,
    exaggeration: float = 1.6,
) -> tuple[skia.Image, tuple[float, float, float, float]]:
    """Shaded relief image from an elevation grid in metres (north at row 0) covering `extent`
    = (lon0, lon1, lat0, lat1). `water` marks sea and lake cells (default: z <= 0); NaN cells are transparent.
    Colour runs from `low` to `high` with height and is lit from the north-west; land cells touching water get
    a light coastline. Returns (image, extent) for `draw_relief` / `draw_basemap(relief=...)`."""
    z = np.asarray(z, dtype=np.float64)
    missing = np.isnan(z)
    wet = (z <= 0) & ~missing if water is None else (np.asarray(water, dtype=bool) & ~missing)
    zf = np.where(wet | missing, 0.0, z)
    lon0, lon1, lat0, lat1 = extent
    rows, cols = zf.shape
    lat_mid = (lat0 + lat1) / 2
    dx = (lon1 - lon0) / cols * _KM_PER_DEG * 1000 * math.cos(math.radians(lat_mid))
    dy = (lat1 - lat0) / rows * _KM_PER_DEG * 1000
    gy, gx = np.gradient(zf, dy, dx)
    slope = np.arctan(np.hypot(gx, gy) * exaggeration)
    aspect = np.arctan2(-gx, gy)
    az, alt = math.radians(azimuth), math.radians(altitude)
    shade = np.clip(np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect + math.pi / 2), 0, 1)
    top = float(z_top if z_top is not None else max(1.0, np.nanpercentile(zf[~wet & ~missing], 99) if (~wet & ~missing).any() else 1.0))
    t = np.clip(zf / top, 0, 1) ** 0.6

    def rgb(h: str) -> np.ndarray:
        c = parse_hex(h)
        return np.array([(c >> 16) & 255, (c >> 8) & 255, c & 255], dtype=np.float64)

    out = rgb(low) * (1 - t[..., None]) + rgb(high) * t[..., None]
    out = out * (0.45 + 0.75 * shade[..., None])
    out[wet] = rgb(water_color)
    if coast:
        edge = ~wet & ~missing & (np.roll(wet, 1, 0) | np.roll(wet, -1, 0) | np.roll(wet, 1, 1) | np.roll(wet, -1, 1))
        out[edge] = out[edge] * 0.4 + rgb(coast) * 0.6
    alpha = np.where(missing, 0, 255).astype(np.uint8)
    rgba = np.ascontiguousarray(np.dstack([np.clip(out, 0, 255).astype(np.uint8), alpha]))
    img = skia.Image.fromarray(rgba, colorType=skia.ColorType.kRGBA_8888_ColorType)
    return img, (float(lon0), float(lon1), float(lat0), float(lat1))


def load_relief(
    path: str | os.PathLike[str], extent: tuple[float, float, float, float] | None = None
) -> tuple[skia.Image, tuple[float, float, float, float]]:
    """A relief PNG made earlier (e.g. by `hillshade` and saved) with its extent, read from `extent` or from a
    sidecar `<name>.json` holding {"extent": [lon0, lon1, lat0, lat1]}."""
    if extent is None:
        side = os.path.splitext(os.fspath(path))[0] + ".json"
        extent = tuple(load_geojson(side)["extent"])  # type: ignore[assignment]
    return load_image(path), tuple(float(v) for v in extent)  # type: ignore[return-value]


def draw_relief(
    canvas: skia.Canvas,
    mv: MapView,
    relief: tuple[skia.Image, tuple[float, float, float, float]],
    alpha: float = 1.0,
) -> None:
    img, (lo0, lo1, la0, la1) = relief
    x0, y1 = mv.xy(lo0, la0)
    x1, y0 = mv.xy(lo1, la1)
    canvas.drawImageRect(img, skia.Rect.MakeLTRB(x0, y0, x1, y1), _SAMPLING, skia.Paint(Alphaf=clamp(alpha)))


def draw_basemap(
    canvas: skia.Canvas,
    mv: MapView,
    land: Any = None,
    lakes: Any = None,
    borders: Any = None,
    relief: tuple[skia.Image, tuple[float, float, float, float]] | None = None,
    coast: bool = True,
    colors: dict[str, str] | None = None,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
) -> None:
    """Water, land, optional shaded relief over the land, lakes, a thin coastline, and dashed borders,
    all clipped to the map rect. Layers are GeoJSON (FeatureCollection, features, or geometries)."""
    a = clamp(alpha)
    if a <= 0.002:
        return
    col = {**map_colors(theme), **(colors or {})}
    canvas.save()
    canvas.clipRect(mv.rect.to_skia())
    canvas.drawRect(mv.rect.to_skia(), skia.Paint(Color=parse_hex(col["water"], a)))
    land_path = area_path(mv, land) if land is not None else None
    if land_path is not None:
        canvas.drawPath(land_path, skia.Paint(Color=parse_hex(col["land"], a), AntiAlias=True))
    if relief is not None:
        draw_relief(canvas, mv, relief, alpha=a)
    if lakes is not None:
        canvas.drawPath(area_path(mv, lakes), skia.Paint(Color=parse_hex(col["water"], a), AntiAlias=True))
    if coast and land_path is not None and relief is None:
        canvas.drawPath(land_path, skia.Paint(Color=parse_hex(col["coast"], 0.55 * a), StrokeWidth=1.5, AntiAlias=True,
                                              Style=skia.Paint.kStroke_Style))
    if borders is not None:
        bp = skia.Paint(Color=parse_hex(col["border"], a), StrokeWidth=2.0, AntiAlias=True, Style=skia.Paint.kStroke_Style)
        bp.setPathEffect(skia.DashPathEffect.Make([10, 8], 0))
        canvas.drawPath(line_path(mv, borders), bp)
    canvas.restore()


def draw_place(
    canvas: skia.Canvas,
    mv: MapView,
    lon: float,
    lat: float,
    name: str,
    marker: str = "dot",
    value: str | None = None,
    color: str | None = None,
    value_color: str | None = None,
    side: str = "right",
    dy: float = 0.0,
    size: float = 30.0,
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
) -> Rect:
    """A point on the map with its name on a backing, optionally followed by a value in its own colour
    (e.g. "Truckee 30.12"). Markers: "dot" (station, city), "airport" (ring with centre dot)."""
    a = clamp(alpha)
    x, y = mv.xy(lon, lat)
    col = color or theme.text
    if a > 0.002:
        if marker == "airport":
            canvas.drawCircle(x, y, 11, skia.Paint(Color=parse_hex(theme.bg, 0.85 * a), AntiAlias=True))
            canvas.drawCircle(x, y, 11, skia.Paint(Color=parse_hex(col, a), Style=skia.Paint.kStroke_Style,
                                                   StrokeWidth=3, AntiAlias=True))
            canvas.drawCircle(x, y, 4.5, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
        else:
            canvas.drawCircle(x, y, 8, skia.Paint(Color=parse_hex(col, a), AntiAlias=True))
            canvas.drawCircle(x, y, 8, skia.Paint(Color=parse_hex(theme.bg, a), Style=skia.Paint.kStroke_Style,
                                                  StrokeWidth=2.5, AntiAlias=True))
    gap = 20.0 if marker == "airport" else 16.0
    runs = [(name, col, "semibold")]
    if value is not None:
        runs = [(name + " ", col, "semibold"), (str(value), value_color or theme.amber, "bold")]
    w = sum(float(make_font(size, weight=wt).measureText(t)) for t, _, wt in runs)
    tx = x + gap if side == "right" else x - gap - w
    return draw_label(canvas, name, tx, y - size * 0.61 + dy, size=size, runs=runs, alpha=a, theme=theme,
                      bboxes=bboxes, label="place")


def draw_scale_bar(
    canvas: skia.Canvas,
    mv: MapView,
    length: float,
    x: float,
    y: float,
    unit: str = "NM",
    alpha: float = 1.0,
    theme: Theme = DEFAULT_THEME,
    bboxes: BBoxCollector | None = None,
) -> Rect:
    """A scale bar `length` units long (NM, km or mi) at (x, y), labelled under the bar."""
    a = clamp(alpha)
    w = length * _UNITS[unit] * mv.px_per_km()
    if a > 0.002:
        p = skia.Paint(Color=parse_hex(theme.text, a), StrokeWidth=3, AntiAlias=True, Style=skia.Paint.kStroke_Style)
        canvas.drawLine(x, y, x + w, y, p)
        canvas.drawLine(x, y - 8, x, y + 8, p)
        canvas.drawLine(x + w, y - 8, x + w, y + 8, p)
    num = f"{length:g} {unit}"
    return draw_label(canvas, num, x + w / 2, y + 12, size=30, align="center", alpha=a, theme=theme, bboxes=bboxes,
                      label="scale")

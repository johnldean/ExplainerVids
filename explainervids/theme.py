"""Theme, palette, typography, and safe-zone layout constants for ExplainerVids.

Visual design system inspired by warm-neutral editorial clarity:
- Warm charcoal dark surfaces (#141414 canvas, #1E1C1C surfaces, #F5F5F4 primary ink)
  plus an optional warm paper light theme (#F2F1F0 canvas, #FAFAFA surfaces, #1E1C1C ink).
- Atmospheric accent families: Sky (focus/primary), Grass (verified/success),
  Sunlight (caution/warm highlight), Coral (error/bottleneck), Violet, and Rose.
- Two-tone borderless status pairs (900 surface / 200 ink on dark; 100 / 900 on light).
- Open-source IBM Plex Sans and IBM Plex Mono typography (auto-cached on first use).
"""

from __future__ import annotations

import os
import urllib.request
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Tuple

import skia

# Video defaults
WIDTH = 1920
HEIGHT = 1080
FPS = 30

# Safe-zone bounds (keeps text clear of top chapter timebar and bottom paused player controls)
TIMEBAR_H = 68
SAFE_LEFT = 84
SAFE_RIGHT = 1836
SAFE_TOP = 92
SAFE_BOTTOM = 945
SAFE_W = SAFE_RIGHT - SAFE_LEFT
SAFE_H = SAFE_BOTTOM - SAFE_TOP

# Readability floors
MIN_ESSENTIAL_FONT_PX = 30
MIN_TIMEBAR_FONT_PX = 24

_FONT_URLS: dict[tuple[str, str], tuple[str, str]] = {
    ("sans", "regular"): (
        "IBMPlexSans-Regular.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-sans/fonts/complete/ttf/IBMPlexSans-Regular.ttf",
    ),
    ("sans", "medium"): (
        "IBMPlexSans-Medium.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-sans/fonts/complete/ttf/IBMPlexSans-Medium.ttf",
    ),
    ("sans", "semibold"): (
        "IBMPlexSans-SemiBold.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-sans/fonts/complete/ttf/IBMPlexSans-SemiBold.ttf",
    ),
    ("sans", "bold"): (
        "IBMPlexSans-Bold.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-sans/fonts/complete/ttf/IBMPlexSans-Bold.ttf",
    ),
    ("mono", "regular"): (
        "IBMPlexMono-Regular.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-mono/fonts/complete/ttf/IBMPlexMono-Regular.ttf",
    ),
    ("mono", "medium"): (
        "IBMPlexMono-Medium.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-mono/fonts/complete/ttf/IBMPlexMono-Medium.ttf",
    ),
    ("mono", "semibold"): (
        "IBMPlexMono-SemiBold.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-mono/fonts/complete/ttf/IBMPlexMono-SemiBold.ttf",
    ),
    ("mono", "bold"): (
        "IBMPlexMono-SemiBold.ttf",
        "https://github.com/IBM/plex/raw/master/packages/plex-mono/fonts/complete/ttf/IBMPlexMono-SemiBold.ttf",
    ),
}


def get_fonts_dir() -> Path:
    base = Path(os.environ.get("EXPLAINERVIDS_CACHE_DIR", Path.home() / ".cache" / "explainervids"))
    return base / "fonts"


def ensure_fonts(timeout: float = 12.0) -> dict[tuple[str, str], Path]:
    """Download open-source IBM Plex Sans and IBM Plex Mono TTFs once into local cache."""
    fdir = get_fonts_dir()
    fdir.mkdir(parents=True, exist_ok=True)
    out: dict[tuple[str, str], Path] = {}
    for key, (fname, url) in _FONT_URLS.items():
        dst = fdir / fname
        if dst.is_file() and dst.stat().st_size > 10_000:
            out[key] = dst
            continue
        tmp = fdir / f".{fname}.{os.getpid()}.part"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ExplainerVids/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if len(data) > 10_000:
                tmp.write_bytes(data)
                tmp.replace(dst)
                out[key] = dst
        except Exception:
            tmp.unlink(missing_ok=True)
    return out


def parse_hex(c: str | int | Tuple[int, int, int] | Tuple[int, int, int, int], alpha: float = 1.0) -> int:
    """Convert hex color ('#7CD8F6' or '#7CD8F680'), RGB(A) tuple, or Skia int into Skia Color."""
    if isinstance(c, int):
        if alpha >= 0.999:
            return c
        a = int(round(skia.ColorGetA(c) * max(0.0, min(1.0, alpha))))
        return skia.ColorSetA(c, a)
    if isinstance(c, tuple):
        if len(c) == 3:
            r, g, b = c
            a = int(round(255 * max(0.0, min(1.0, alpha))))
        else:
            r, g, b, a0 = c
            a = int(round(a0 * max(0.0, min(1.0, alpha))))
        return skia.Color(int(r), int(g), int(b), max(0, min(255, a)))
    s = c.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        a = int(round(255 * max(0.0, min(1.0, alpha))))
    elif len(s) == 8:
        r, g, b, a0 = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16)
        a = int(round(a0 * max(0.0, min(1.0, alpha))))
    else:
        raise ValueError(f"Unsupported color string: {c!r}")
    return skia.Color(r, g, b, max(0, min(255, a)))


def lerp_color(c1: str | int, c2: str | int, t: float) -> int:
    """Linearly interpolate between two colors in sRGB."""
    t = max(0.0, min(1.0, float(t)))
    a = parse_hex(c1)
    b = parse_hex(c2)
    r = int(round(skia.ColorGetR(a) + (skia.ColorGetR(b) - skia.ColorGetR(a)) * t))
    g = int(round(skia.ColorGetG(a) + (skia.ColorGetG(b) - skia.ColorGetG(a)) * t))
    bl = int(round(skia.ColorGetB(a) + (skia.ColorGetB(b) - skia.ColorGetB(a)) * t))
    al = int(round(skia.ColorGetA(a) + (skia.ColorGetA(b) - skia.ColorGetA(a)) * t))
    return skia.Color(r, g, bl, al)


@dataclass(frozen=True)
class Theme:
    """Warm-neutral atmospheric explainer theme (dark charcoal default, light paper option)."""

    name: str = "dark"
    is_dark: bool = True

    # Warm charcoal neutral ramp (Gray 950 -> 50)
    bg: str = "#141414"          # Gray 950 canvas
    bg_center: str = "#1B1A19"   # Subtle warm center lift
    surface: str = "#1E1C1C"     # Gray 900 reading / card surface
    surface_hi: str = "#282625"  # Elevated quiet surface
    surface_code: str = "#181716"
    selection: str = "#363636"   # Gray 800 soft selection
    border: str = "#333230"      # Subtle warm hairline (~16% ink)
    border_hi: str = "#4F4D4B"   # Gray 700 crisp divider

    # Warm ivory & stone typography
    text: str = "#F5F5F4"        # Gray 50 primary ink
    text_muted: str = "#BCBDB9"  # Gray 300 supporting ink
    text_dim: str = "#7C7D79"    # Gray 500 metadata / eyebrows

    # Brand atmospheric accent families (Sky first, then Grass, Sunlight, Coral, Violet, Rose)
    blue: str = "#7CD8F6"        # Sky V-400 (primary focus / highlight)
    sky: str = "#7CD8F6"         # Alias for Sky V-400
    sky_muted: str = "#6FADC0"   # Sky M-400 (signature muted sky)
    cyan: str = "#4ACCF3"        # Sky V-500 (bright sky accent)
    teal: str = "#6FADC0"        # Sky M-400 (signature muted sky)
    sky_deep: str = "#17667D"    # Sky M-700 (deep sky)
    green: str = "#67D391"       # Grass V-400 (verified / safe)
    grass: str = "#53826B"       # Grass M-500 (muted sage grass)
    amber: str = "#FFC368"       # Sunlight V-400 (warm highlight / caution)
    orange: str = "#F0BF74"      # Sunlight M-400 (warm gold)
    red: str = "#E85F4F"         # Coral V-400 (bottleneck / error)
    coral: str = "#CB776A"       # Coral M-400 (muted coral)
    purple: str = "#9B7DD3"      # Violet V-400 (secondary series)
    pink: str = "#D79FB3"        # Rose M-300 (soft extension)
    earth: str = "#B99F7B"       # Earth M-300 (warm sand accent)

    # Two-tone borderless status pairs (background, ink, dot)
    info_bg: str = "#14272C"     # Sky M-900
    info_fg: str = "#C8EEFA"     # Sky V-200
    safe_bg: str = "#14291F"     # Grass M-900
    safe_fg: str = "#BEECCC"     # Grass V-200
    caution_bg: str = "#2D200E"  # Sunlight M-900
    caution_fg: str = "#F3DFB9"  # Sunlight M-200
    danger_bg: str = "#371B18"   # Coral M-900
    danger_fg: str = "#EEC9C1"   # Coral M-200

    sans_candidates: tuple[str, ...] = (
        "IBM Plex Sans",
        "Inter",
        "Adwaita Sans",
        "Liberation Sans",
        "DejaVu Sans",
        "Helvetica Neue",
        "Arial",
    )
    mono_candidates: tuple[str, ...] = (
        "IBM Plex Mono",
        "JetBrainsMono NF",
        "JetBrains Mono",
        "Adwaita Mono",
        "Liberation Mono",
        "DejaVu Sans Mono",
        "Menlo",
    )
    serif_candidates: tuple[str, ...] = (
        "Newsreader",
        "Liberation Serif",
        "DejaVu Serif",
        "Georgia",
        "Times New Roman",
    )
    radius: float = 12.0
    stroke_w: float = 2.0

    def palette(self) -> list[str]:
        """Ordered comparison series palette starting with Sky."""
        return [self.sky, self.green, self.amber, self.coral, self.purple, self.teal, self.pink, self.earth]

    def status_pair(self, role: str) -> tuple[str, str]:
        """Return two-tone borderless (background, foreground) pair for info|safe|caution|danger."""
        if role in ("safe", "success", "pass", "ok"):
            return (self.safe_bg, self.safe_fg)
        if role in ("caution", "warn", "warning", "pending"):
            return (self.caution_bg, self.caution_fg)
        if role in ("danger", "error", "fail"):
            return (self.danger_bg, self.danger_fg)
        return (self.info_bg, self.info_fg)


LIGHT_THEME = Theme(
    name="light",
    is_dark=False,
    bg="#F2F1F0",
    bg_center="#F7F6F4",
    surface="#FAFAFA",
    surface_hi="#FFFFFF",
    surface_code="#EAE9E6",
    selection="#E4E3E0",
    border="#DADBD7",
    border_hi="#BCBDB9",
    text="#1E1C1C",
    text_muted="#4F4D4B",
    text_dim="#7C7D79",
    blue="#17667D",
    sky="#17667D",
    sky_muted="#4C8DA2",
    cyan="#286F85",
    teal="#4C8DA2",
    sky_deep="#14272C",
    green="#225F41",
    grass="#53826B",
    amber="#8A5A0B",
    orange="#AC803F",
    red="#73332C",
    coral="#B64C40",
    purple="#4C3C6A",
    pink="#6D334C",
    earth="#594725",
    info_bg="#E7F1F4",
    info_fg="#14272C",
    safe_bg="#E2EFE2",
    safe_fg="#14291F",
    caution_bg="#F4EED9",
    caution_fg="#2D200E",
    danger_bg="#F5DED8",
    danger_fg="#371B18",
)

DEFAULT_THEME = Theme()
THEMES: dict[str, Theme] = {
    "dark": DEFAULT_THEME,
    "light": LIGHT_THEME,
}


def get_theme(name: str | None = None) -> Theme:
    """Resolve a theme by name ('dark' or 'light')."""
    if not name:
        return DEFAULT_THEME
    return THEMES.get(str(name).strip().lower(), DEFAULT_THEME)


@lru_cache(maxsize=64)
def resolve_typeface(kind: str = "sans", weight: str = "regular", italic: bool = False) -> skia.Typeface:
    """Resolve IBM Plex Sans / Mono from local cache first, then installed system typefaces."""
    # Prefer cached SIL OFL IBM Plex TTFs for consistent cross-platform typography
    w_key = weight if weight in ("regular", "medium", "semibold", "bold") else "regular"
    if not italic and (kind, w_key) in _FONT_URLS:
        fname = _FONT_URLS[(kind, w_key)][0]
        cached = get_fonts_dir() / fname
        if cached.is_file() and cached.stat().st_size > 10_000:
            tf = skia.Typeface.MakeFromFile(str(cached))
            if tf is not None:
                return tf

    theme = DEFAULT_THEME
    if kind == "mono":
        candidates = theme.mono_candidates
    elif kind == "serif":
        candidates = theme.serif_candidates
    else:
        candidates = theme.sans_candidates

    slant = skia.FontStyle.kItalic_Slant if italic else skia.FontStyle.kUpright_Slant
    if weight == "bold":
        style = skia.FontStyle(skia.FontStyle.kBold_Weight, skia.FontStyle.kNormal_Width, slant)
    elif weight == "semibold":
        style = skia.FontStyle(skia.FontStyle.kSemiBold_Weight, skia.FontStyle.kNormal_Width, slant)
    elif weight == "medium":
        style = skia.FontStyle(skia.FontStyle.kMedium_Weight, skia.FontStyle.kNormal_Width, slant)
    else:
        style = skia.FontStyle(skia.FontStyle.kNormal_Weight, skia.FontStyle.kNormal_Width, slant)

    for fam in candidates:
        tf = skia.Typeface(fam, style)
        if tf is not None and tf.getFamilyName():
            got = tf.getFamilyName().lower()
            if fam.split()[0].lower() in got:
                return tf
    return skia.Typeface.MakeDefault()


@lru_cache(maxsize=256)
def make_font(size: float, kind: str = "sans", weight: str = "regular", italic: bool = False) -> skia.Font:
    """Create a crisp anti-aliased Skia Font."""
    tf = resolve_typeface(kind=kind, weight=weight, italic=italic)
    font = skia.Font(tf, float(size))
    font.setSubpixel(True)
    font.setEdging(skia.Font.Edging.kAntiAlias)
    return font

"""Geometry primitives, declarative layout splits, and bounding-box collection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import skia

from explainervids.theme import SAFE_H, SAFE_LEFT, SAFE_TOP, SAFE_W


@dataclass(frozen=True)
class Rect:
    """Axis-aligned layout rectangle in pixel coordinates."""

    x: float
    y: float
    w: float
    h: float

    @property
    def left(self) -> float:
        return self.x

    @property
    def top(self) -> float:
        return self.y

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5

    @property
    def center(self) -> tuple[float, float]:
        return (self.cx, self.cy)

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    def to_skia(self) -> skia.Rect:
        return skia.Rect.MakeXYWH(float(self.x), float(self.y), float(self.w), float(self.h))

    def translate(self, dx: float, dy: float) -> Rect:
        return Rect(self.x + dx, self.y + dy, self.w, self.h)

    def inset(self, dx: float, dy: float | None = None) -> Rect:
        iy = dx if dy is None else dy
        return Rect(
            self.x + dx,
            self.y + iy,
            max(0.0, self.w - 2.0 * dx),
            max(0.0, self.h - 2.0 * iy),
        )

    def pad(
        self,
        top: float,
        right: float | None = None,
        bottom: float | None = None,
        left: float | None = None,
    ) -> Rect:
        """Apply CSS-style inner padding (top, right, bottom, left)."""
        if right is None and bottom is None and left is None:
            r = b = l = top
        elif bottom is None and left is None:
            r = l = right if right is not None else top
            b = top
        elif left is None:
            r = l = right if right is not None else top
            b = bottom if bottom is not None else top
        else:
            r = right if right is not None else top
            b = bottom if bottom is not None else top
            l = left
        return Rect(
            self.x + l,
            self.y + top,
            max(0.0, self.w - l - r),
            max(0.0, self.h - top - b),
        )

    def split_h(self, ratios: Sequence[float], gap: float = 28.0) -> list[Rect]:
        """Split horizontally into left-to-right columns proportional to `ratios`."""
        weights = [max(0.0, float(r)) for r in ratios]
        n = len(weights)
        if n == 0:
            return []
        total_w = sum(weights)
        if total_w <= 0.0:
            weights = [1.0] * n
            total_w = float(n)
        usable = max(0.0, self.w - gap * (n - 1))
        out: list[Rect] = []
        cursor = self.x
        for i, weight in enumerate(weights):
            col_w = usable * (weight / total_w)
            out.append(Rect(cursor, self.y, col_w, self.h))
            cursor += col_w + gap
        return out

    def split_v(self, ratios: Sequence[float], gap: float = 24.0) -> list[Rect]:
        """Split vertically into top-to-bottom rows proportional to `ratios`."""
        weights = [max(0.0, float(r)) for r in ratios]
        n = len(weights)
        if n == 0:
            return []
        total_w = sum(weights)
        if total_w <= 0.0:
            weights = [1.0] * n
            total_w = float(n)
        usable = max(0.0, self.h - gap * (n - 1))
        out: list[Rect] = []
        cursor = self.y
        for weight in weights:
            row_h = usable * (weight / total_w)
            out.append(Rect(self.x, cursor, self.w, row_h))
            cursor += row_h + gap
        return out

    def grid(self, rows: int, cols: int, gap_x: float = 24.0, gap_y: float = 24.0) -> list[list[Rect]]:
        """Divide into a `rows x cols` grid of equal cells."""
        if rows <= 0 or cols <= 0:
            return []
        row_rects = self.split_v([1.0] * rows, gap=gap_y)
        return [r.split_h([1.0] * cols, gap=gap_x) for r in row_rects]

    def intersects(self, other: Rect, margin: float = 0.0) -> bool:
        """Return True if rects overlap when each edge is expanded by `margin`.

        A negative margin requires strict overlap deeper than `-2 * margin` in both axes
        (e.g. `margin=-2.0` checks for > 4 px overlap in both width and height).
        """
        ox = min(self.right, other.right) - max(self.x, other.x)
        oy = min(self.bottom, other.bottom) - max(self.y, other.y)
        thresh = -2.0 * margin
        return ox > thresh and oy > thresh

    def intersection_area(self, other: Rect) -> float:
        ox = max(0.0, min(self.right, other.right) - max(self.x, other.x))
        oy = max(0.0, min(self.bottom, other.bottom) - max(self.y, other.y))
        return ox * oy

    def contains(self, other: Rect, tol: float = 2.0) -> bool:
        return (
            self.x - tol <= other.x
            and self.y - tol <= other.y
            and self.right + tol >= other.right
            and self.bottom + tol >= other.bottom
        )

    def as_dict(self) -> dict[str, float]:
        return {
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "w": round(self.w, 1),
            "h": round(self.h, 1),
            "right": round(self.right, 1),
            "bottom": round(self.bottom, 1),
        }


SAFE_RECT = Rect(SAFE_LEFT, SAFE_TOP, SAFE_W, SAFE_H)


@dataclass
class BBoxRecord:
    """Tracked visual element bounding box for automated layout verification."""

    label: str
    rect: Rect
    kind: str
    font_size: float | None = None
    group: str | None = None
    check_overlap: bool = True
    essential: bool = True


@dataclass
class BBoxCollector:
    """Collects BBoxRecord items emitted by primitives during a frame draw."""

    records: list[BBoxRecord] = field(default_factory=list)

    def add(self, record: BBoxRecord) -> None:
        self.records.append(record)

    def record(
        self,
        label: str,
        rect: Rect,
        kind: str = "box",
        font_size: float | None = None,
        group: str | None = None,
        check_overlap: bool = True,
        essential: bool = True,
    ) -> None:
        self.records.append(
            BBoxRecord(
                label=label,
                rect=rect,
                kind=kind,
                font_size=font_size,
                group=group,
                check_overlap=check_overlap,
                essential=essential,
            )
        )

    def clear(self) -> None:
        self.records.clear()

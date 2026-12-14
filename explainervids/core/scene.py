"""Scene context, cue timing queries, and Scene base/builder class."""

from __future__ import annotations

from typing import Callable

import skia

from explainervids.core.easing import EaseFn, clamp, ease_in_out_cubic, ease_out_cubic
from explainervids.core.layout import BBoxCollector
from explainervids.core.timebar import draw_timebar
from explainervids.theme import DEFAULT_THEME, FPS, TIMEBAR_H, WIDTH, Theme

DrawFn = Callable[[skia.Canvas, float, BBoxCollector | None], None]


class SceneContext:
    """Provides cue timing queries and theme access for a single scene."""

    def __init__(
        self,
        scene_id: str,
        scene_data: dict,
        timeline: dict,
        theme: Theme = DEFAULT_THEME,
    ) -> None:
        self.scene_id = scene_id
        self.scene_data = scene_data
        self.timeline = timeline
        self.theme = theme

        self.id: str = str(scene_data.get("id", scene_id))
        self.title: str = str(scene_data.get("title", scene_id))
        self.chapter_index: int = int(scene_data.get("chapter_index", 1))
        self.chapter_title: str = str(scene_data.get("chapter_title", ""))
        self.start: float = float(scene_data.get("start", 0.0))
        self.end: float = float(scene_data.get("end", self.start + float(scene_data.get("duration", 0.0))))
        self.duration: float = float(scene_data.get("duration", max(0.0, self.end - self.start)))
        self.cues: list[dict] = list(scene_data.get("cues", []))
        self.chapter_number: int | None = next(
            (ch.get("number") for ch in timeline.get("chapters", []) if ch.get("index") == self.chapter_index), None
        )
        # Question stop this scene belongs to (0 = none), and its place among the stop's scenes (1-based).
        self.stop: int = int(scene_data.get("stop", 0) or 0)
        stop = next((s for s in timeline.get("stops", []) if s.get("index") == self.stop), None) if self.stop else None
        ids = [str(i) for i in (stop or {}).get("scene_ids", [])]
        self.stop_title: str = str((stop or {}).get("title", ""))
        self.stop_slides: int = len(ids)
        self.stop_slide: int = ids.index(self.id) + 1 if self.id in ids else 0

        self._cue_map: dict[str, dict] = {}
        for raw in self.cues:
            cid = str(raw["id"])
            entry = dict(raw)
            if "local_start" not in entry:
                entry["local_start"] = float(entry.get("start", self.start)) - self.start
            if "local_end" not in entry:
                entry["local_end"] = float(entry.get("end", entry["local_start"] + float(entry.get("duration", 0.0)))) - (
                    self.start if "end" in entry else 0.0
                )
            if "duration" not in entry:
                entry["duration"] = max(0.0, float(entry["local_end"]) - float(entry["local_start"]))
            self._cue_map[cid] = entry

    def cue(self, cid: str) -> dict:
        if cid not in self._cue_map:
            avail = ", ".join(self._cue_map.keys())
            raise KeyError(f"Unknown cue id {cid!r} in scene {self.scene_id!r} (available: {avail})")
        return self._cue_map[cid]

    def at(self, cid: str, offset: float = 0.0) -> float:
        """Return scene-local start time of cue `cid` plus `offset` seconds."""
        return float(self.cue(cid)["local_start"]) + float(offset)

    def end_of(self, cid: str, offset: float = 0.0) -> float:
        """Return scene-local end time of cue `cid` plus `offset` seconds."""
        return float(self.cue(cid)["local_end"]) + float(offset)

    def progress(
        self,
        t: float,
        cid: str,
        dur: float = 0.55,
        offset: float = 0.0,
        ease: EaseFn = ease_out_cubic,
    ) -> float:
        """Return eased animation progress in [0, 1] starting at cue `cid` (+ `offset`)."""
        t0 = self.at(cid, offset=offset)
        if dur <= 1e-9:
            return 1.0 if t >= t0 else 0.0
        return float(ease(clamp((t - t0) / dur)))

    def span(
        self,
        t: float,
        cid_start: str,
        cid_end: str | None = None,
        ease: EaseFn = ease_in_out_cubic,
    ) -> float:
        """Return eased progress in [0, 1] spanning from start of `cid_start` to end of `cid_end`."""
        t0 = self.at(cid_start)
        t1 = self.end_of(cid_end) if cid_end is not None else self.end_of(cid_start)
        span_dur = max(1e-9, t1 - t0)
        return float(ease(clamp((t - t0) / span_dur)))

    def is_active(self, t: float, cid: str) -> bool:
        c = self.cue(cid)
        return float(c["local_start"]) <= t < float(c["local_end"])

    def active_cue_id(self, t: float) -> str | None:
        for c in self._cue_map.values():
            if float(c["local_start"]) <= t < float(c["local_end"]):
                return str(c["id"])
        return None

    def global_time(self, t: float) -> float:
        """Convert scene-local time `t` to global timeline seconds."""
        return self.start + float(t)


class Scene:
    """Base class and declarative builder for a ExplainerVids scene."""

    def __init__(
        self,
        ctx: SceneContext,
        continuous: bool = False,
        show_timebar: bool = True,
        draw_fn: DrawFn | None = None,
    ) -> None:
        self.ctx = ctx
        self.continuous = bool(continuous)
        self.show_timebar = bool(show_timebar)
        self._active_intervals: list[tuple[float, float]] = []
        self._static_locked = False
        self._draw_fns: list[DrawFn] = []
        if draw_fn is not None:
            self._draw_fns.append(draw_fn)

    def mark_active(self, start: float, end: float) -> Scene:
        """Register an animated scene-local interval [start, end] for static-frame deduplication."""
        a, b = float(start), float(end)
        if b < a:
            a, b = b, a
        self._active_intervals.append((a, b))
        return self

    def mark_cue_active(
        self,
        cid: str,
        dur: float | None = None,
        offset: float = 0.0,
        pad_after: float = 0.0,
    ) -> Scene:
        """Register an active interval anchored to a cue's local start time.

        If `dur` is provided, marks `[start + offset, start + offset + dur + pad_after]`.
        Otherwise covers the full cue duration `[start + offset, end + pad_after]`.
        """
        t0 = self.ctx.at(cid, offset=offset)
        if dur is not None:
            t1 = t0 + max(0.0, float(dur)) + max(0.0, float(pad_after))
        else:
            t1 = self.ctx.end_of(cid) + max(0.0, float(pad_after))
        return self.mark_active(t0, t1)

    def mark_cues_active(self, dur: float = 0.65, offset: float = 0.0) -> Scene:
        """Register active animation windows at the start of every cue in this scene."""
        for c in self.ctx.cues:
            self.mark_cue_active(str(c["id"]), dur=dur, offset=offset)
        return self

    def mark_static(self) -> Scene:
        """Declare that the scene body is static after frame 0 unless active intervals are added."""
        self._static_locked = True
        return self

    def on_draw(self, fn: DrawFn) -> DrawFn:
        """Register a draw callback `fn(canvas, t, bboxes)` (usable as a decorator)."""
        self._draw_fns.append(fn)
        return fn

    def is_body_dynamic(self, t: float, dt: float = 1.0 / FPS) -> bool:
        """Return True when the scene body (below the timebar) must be re-rendered at time `t`.

        When False, the render engine can keep the cached 1920x1012 scene body and redraw
        only the 68px top timebar clip for smooth 30 fps playhead motion at minimal cost.
        """
        if self.continuous:
            return True
        if t <= dt * 0.5:
            return True
        if not self._active_intervals:
            return not self._static_locked
        # Include the first frame immediately following each interval end so final settled states render.
        for s, e in self._active_intervals:
            if (s - 1e-6) <= t <= (e + dt + 1e-6):
                return True
        return False

    def is_dynamic(self, t: float, dt: float = 1.0 / FPS) -> bool:
        """Alias for `is_body_dynamic(t, dt)` for render-engine static-frame deduplication."""
        return self.is_body_dynamic(t, dt=dt)

    def render(self, canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None = None) -> None:
        """Render scene body at scene-local time `t`. Override in subclasses or use `on_draw`."""
        for fn in self._draw_fns:
            fn(canvas, t, bboxes)

    def draw_timebar_only(self, canvas: skia.Canvas, t: float) -> None:
        """Redraw only the top 68px timebar region clipped cleanly over an existing frame."""
        if not self.show_timebar:
            return
        canvas.save()
        canvas.clipRect(skia.Rect.MakeXYWH(0.0, 0.0, float(WIDTH), float(TIMEBAR_H)))
        draw_timebar(canvas, self.ctx.timeline, self.ctx.global_time(t), self.ctx.theme)
        canvas.restore()

    def draw(self, canvas: skia.Canvas, t: float, bboxes: BBoxCollector | None = None) -> None:
        """Draw the full frame (scene body + optional top chapter timebar)."""
        self.render(canvas, t, bboxes)
        if self.show_timebar:
            draw_timebar(canvas, self.ctx.timeline, self.ctx.global_time(t), self.ctx.theme)

    def check_times(self) -> list[float]:
        """Representative local timestamps inspected by automated layout verification."""
        dur = max(0.0, self.ctx.duration)
        times: list[float] = []
        for c in self.ctx.cues:
            c_id = str(c["id"])
            entry = self.ctx.cue(c_id)
            s = float(entry["local_start"])
            e = float(entry["local_end"])
            mid = clamp((s + e) * 0.5, 0.0, dur)
            near_end = clamp(max(s, e - 0.05), 0.0, dur)
            times.append(mid)
            times.append(near_end)
        if not times:
            times = [clamp(dur * 0.5, 0.0, dur), clamp(max(0.0, dur - 0.05), 0.0, dur)]
        # Deduplicate while keeping sorted order.
        unique: list[float] = []
        for val in sorted(times):
            if not unique or abs(val - unique[-1]) > 1e-4:
                unique.append(val)
        return unique

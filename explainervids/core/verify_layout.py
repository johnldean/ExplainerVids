"""Automated bounding-box overlap, safe-zone, and readability verification."""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Callable

import skia

from explainervids.core.layout import BBoxCollector, BBoxRecord
from explainervids.core.scene import Scene, SceneContext
from explainervids.theme import (
    DEFAULT_THEME,
    HEIGHT,
    MIN_ESSENTIAL_FONT_PX,
    SAFE_BOTTOM,
    SAFE_LEFT,
    SAFE_RIGHT,
    SAFE_TOP,
    WIDTH,
    Theme,
)


def _check_records(
    scene_id: str,
    t: float,
    records: list[BBoxRecord],
) -> tuple[list[dict], list[dict]]:
    violations: list[dict] = []
    warnings: list[dict] = []

    # 1. Pairwise overlap checks
    n = len(records)
    for i in range(n):
        a = records[i]
        if not a.check_overlap:
            continue
        for j in range(i + 1, n):
            b = records[j]
            if not b.check_overlap:
                continue
            if a.group is not None and a.group == b.group:
                continue
            if a.rect.contains(b.rect, tol=2.0) or b.rect.contains(a.rect, tol=2.0):
                continue
            if a.rect.intersects(b.rect, margin=-2.0):
                ox = min(a.rect.right, b.rect.right) - max(a.rect.x, b.rect.x)
                oy = min(a.rect.bottom, b.rect.bottom) - max(a.rect.y, b.rect.y)
                violations.append(
                    {
                        "kind": "overlap",
                        "scene_id": scene_id,
                        "t": round(float(t), 3),
                        "a": a.label,
                        "b": b.label,
                        "overlap_px": [round(ox, 1), round(oy, 1)],
                        "a_rect": a.rect.as_dict(),
                        "b_rect": b.rect.as_dict(),
                    }
                )

    # 2. Safe-zone & minimum font-size checks
    for rec in records:
        if not rec.essential:
            continue
        r = rec.rect
        reasons: list[str] = []
        if r.bottom > SAFE_BOTTOM:
            reasons.append(f"bottom {r.bottom:.1f} > SAFE_BOTTOM {SAFE_BOTTOM}")
        if r.top < SAFE_TOP - 8:
            reasons.append(f"top {r.top:.1f} < SAFE_TOP-8 {SAFE_TOP - 8}")
        if r.left < 0:
            reasons.append(f"left {r.left:.1f} < 0")
        if r.right > WIDTH:
            reasons.append(f"right {r.right:.1f} > WIDTH {WIDTH}")
        if reasons:
            violations.append(
                {
                    "kind": "safe_zone",
                    "scene_id": scene_id,
                    "t": round(float(t), 3),
                    "label": rec.label,
                    "reasons": reasons,
                    "rect": r.as_dict(),
                }
            )
        else:
            if r.left < SAFE_LEFT - 8 or r.right > SAFE_RIGHT + 8:
                warnings.append(
                    {
                        "kind": "horizontal_margin",
                        "scene_id": scene_id,
                        "t": round(float(t), 3),
                        "label": rec.label,
                        "rect": r.as_dict(),
                    }
                )

        if rec.font_size is not None and rec.font_size < MIN_ESSENTIAL_FONT_PX:
            violations.append(
                {
                    "kind": "font_size",
                    "scene_id": scene_id,
                    "t": round(float(t), 3),
                    "label": rec.label,
                    "font_size": round(float(rec.font_size), 1),
                    "min_font_size": MIN_ESSENTIAL_FONT_PX,
                    "rect": r.as_dict(),
                }
            )

    return violations, warnings


def check_scene_layout(
    scene: Scene,
    ctx: SceneContext,
    timeline: dict,
) -> dict:
    """Verify bounding boxes across `scene.check_times()` without full-frame pixel rasterization."""
    from explainervids.primitives.shaders import suppress_shaders

    # A 1x1 surface executes all Skia text measurement and bbox collection with zero pixel fill cost.
    surface = skia.Surface(1, 1)
    canvas = surface.getCanvas()
    times = scene.check_times()

    all_violations: list[dict] = []
    all_warnings: list[dict] = []

    with suppress_shaders():
        for t in times:
            bboxes = BBoxCollector()
            scene.draw(canvas, float(t), bboxes)
            v, w = _check_records(ctx.scene_id, float(t), bboxes.records)
            all_violations.extend(v)
            all_warnings.extend(w)

    return {
        "ok": len(all_violations) == 0,
        "scene_id": ctx.scene_id,
        "checked_moments": len(times),
        "violations": all_violations,
        "warnings": all_warnings,
    }


def _invoke_scene_loader(scene_loader: Callable, scene_id: str, ctx: SceneContext, timeline: dict) -> Scene:
    sig = inspect.signature(scene_loader)
    params = [
        p
        for p in sig.parameters.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
    if has_varargs or len(params) >= 2:
        if len(params) >= 3:
            return scene_loader(scene_id, ctx, timeline)
        return scene_loader(scene_id, ctx)
    return scene_loader(ctx)


def check_project_layout(
    project_dir: Path | str,
    timeline: dict,
    scene_loader: Callable,
    theme: Theme = DEFAULT_THEME,
) -> dict:
    """Verify all scenes in `timeline` and write `build/overlap_report.json`."""
    proj = Path(project_dir)
    checked_moments = 0
    violations: list[dict] = []
    warnings: list[dict] = []
    per_scene: list[dict] = []

    for scene_data in timeline.get("scenes", []):
        sid = str(scene_data["id"])
        ctx = SceneContext(sid, scene_data, timeline, theme=theme)
        scene = _invoke_scene_loader(scene_loader, sid, ctx, timeline)
        res = check_scene_layout(scene, ctx, timeline)
        checked_moments += int(res["checked_moments"])
        violations.extend(res["violations"])
        warnings.extend(res["warnings"])
        per_scene.append(
            {
                "scene_id": sid,
                "ok": res["ok"],
                "checked_moments": res["checked_moments"],
                "violation_count": len(res["violations"]),
                "warning_count": len(res["warnings"]),
            }
        )

    report = {
        "ok": len(violations) == 0,
        "checked_moments": checked_moments,
        "violations": violations,
        "warnings": warnings,
        "scenes": per_scene,
    }

    report_path = proj / "build" / "overlap_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report

"""Render, preview, and video assembly pipeline for ExplainerVids."""

from explainervids.render.assemble import assemble_video, final_check
from explainervids.render.engine import (
    build_scene_instance,
    compute_scene_hash,
    find_scene_file,
    load_scene_module,
    make_scene_loader,
    render_project,
    scene_body_key,
)
from explainervids.render.preview import render_previews

__all__ = [
    "assemble_video",
    "build_scene_instance",
    "compute_scene_hash",
    "final_check",
    "find_scene_file",
    "load_scene_module",
    "make_scene_loader",
    "render_previews",
    "render_project",
    "scene_body_key",
]

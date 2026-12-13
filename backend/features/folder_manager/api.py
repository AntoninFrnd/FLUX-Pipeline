"""Public door of folder_manager: the only module other code imports from features.folder_manager.

folder_manager owns the folders of a project on disk: project_config.json, asset / sequence /
shot folders, the Painter presets of the project and the Houdini scenes FLUX generates (render
scene of a sequence, hython). Most functions are re-exported as they are; render_resolution and
find_hython wrap two private helpers that other features need, so they keep one implementation.
"""

from __future__ import annotations

from pathlib import Path

from features.folder_manager import houdini_render_scene, houdini_scene_template
from features.folder_manager.asset_creator import create_asset, heal_tokens_from_disk, list_assets
from features.folder_manager.houdini_render_scene import (
    MIN_SHOT_BLOCKS,
    create_sequence_render_scene,
    create_sequence_render_scene_async,
    find_render_scene,
    render_scene_base,
    sequence_shots,
)
from features.folder_manager.project_config import (
    ensure_project_config,
    is_direct_project_dir,
    project_config_path,
    read_project_config,
    validate_project_config,
)
from features.folder_manager.project_init import set_painter_presets
from features.folder_manager.seq_shot_creator import create_shot, ensure_shot_base, update_sequence

__all__ = [
    "MIN_SHOT_BLOCKS",
    "create_asset",
    "create_sequence_render_scene",
    "create_sequence_render_scene_async",
    "create_shot",
    "ensure_project_config",
    "ensure_shot_base",
    "find_hython",
    "find_render_scene",
    "heal_tokens_from_disk",
    "is_direct_project_dir",
    "list_assets",
    "project_config_path",
    "read_project_config",
    "render_resolution",
    "render_scene_base",
    "sequence_shots",
    "set_painter_presets",
    "update_sequence",
    "validate_project_config",
]


def render_resolution(project_path: Path) -> list[int]:
    """[width, height] the render scene of this project uses (project_config.json, else FLUX's default)."""
    return houdini_render_scene._resolution(project_path)  # pyright: ignore[reportPrivateUsage]


def find_hython() -> Path | None:
    """hython(.exe) next to the Houdini FLUX found on this machine, or None."""
    return houdini_scene_template._find_hython()  # pyright: ignore[reportPrivateUsage]

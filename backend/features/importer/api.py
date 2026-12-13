"""Public door of importer: the only module other code imports from features.importer.

The importer resolves what a DCC should load (an entity's publish, a library item, a shot's
animation), probes USD files for their default prim, tracks what a scene imported so it can be
updated, and lists the project's folders and files for the file browser.
"""

from __future__ import annotations

from features.importer.anim_apply import anim_file, build_anim_layer, list_anims
from features.importer.file_browser import get_file_info, list_files_immediate, list_folders
from features.importer.import_tracking import plan_updates, source_stamp
from features.importer.import_tracking import summary as import_update_summary
from features.importer.importer_resolve import (
    ENTITY_KEYS,
    entity_base,
    get_available_variants,
    get_available_versions,
    get_import_tokens,
    get_project_list,
    path_to_tokens,
    resolve_import_path,
)
from features.importer.library_import import (
    importer_source_for_file,
    library_items,
    probe_file,
    resolve_library_item,
)
from features.importer.load_target import load_targets
from features.importer.shot_anim import list_asset_clips, list_shot_anims
from features.importer.usd_probe import USD_EXTS, probe_usd, reference_prim_path

__all__ = [
    "ENTITY_KEYS",
    "USD_EXTS",
    "anim_file",
    "build_anim_layer",
    "entity_base",
    "get_available_variants",
    "get_available_versions",
    "get_file_info",
    "get_import_tokens",
    "get_project_list",
    "import_update_summary",
    "importer_source_for_file",
    "library_items",
    "list_anims",
    "list_asset_clips",
    "list_files_immediate",
    "list_folders",
    "list_shot_anims",
    "load_targets",
    "path_to_tokens",
    "plan_updates",
    "probe_file",
    "probe_usd",
    "reference_prim_path",
    "resolve_import_path",
    "resolve_library_item",
    "source_stamp",
]

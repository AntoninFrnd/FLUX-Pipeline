"""Public door of importer: the only module other code imports from features.importer.

The flux_importer brick resolves which published file a DCC loads for an entity, lists a project's folders and
files for the file browser, and tells which scene imports are behind their publish. This door plugs in what only
FLUX knows, read at each call so test fixtures are followed: the publish store (core.publish_store), the project
tokens (core.tokens_store), the projects folder (core.paths) and the modif logs.

The USD load half (anim_apply, library_import, load_target, shot_anim, usd_probe) stays in this package, inside
the quarantined USD block, until the USD rewrite; this door re-exports it unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import cast

from core import paths, tokens_store
from core.publish_store import last_pointer, modif_log, publish_layout, resolve
from flux_importer import (
    ENTITY_KEYS,
    FileBrowser,
    ImportResolver,
    LogsCache,
    TtlCache,
    list_files_immediate,
    list_folders,
    plan_updates,
    source_stamp,
)
from flux_importer import summary as import_update_summary
from flux_naming.constants import LAST_LABEL
from flux_naming.tokens import TokensDocument

from features.importer.anim_apply import anim_file, build_anim_layer, list_anims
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

# Menu scans of every resolver built here, kept a few seconds (one cache for the whole backend).
_CACHE = TtlCache()


def get_project_list() -> list[str]:
    """Names of all FLUX projects found in the projects folder."""
    return _resolver().project_list()


def get_import_tokens(project_path: Path) -> dict[str, object]:
    """Token sections the importer menus need, plus the tasks of every step."""
    return _resolver().import_tokens(project_path)


def entity_base(project_path: Path, entity: dict[str, object]) -> str:
    """Publish base of *entity*: project_..._step_task_variant (no version); KeyError when refused."""
    return _resolver().entity_base(project_path, entity)


def get_available_variants(project_path: Path, entity: dict[str, object]) -> list[str]:
    """Variant folders on disk for *entity* (step + task), the default variant first."""
    return _resolver().available_variants(project_path, entity)


def get_available_versions(project_path: Path, entity: dict[str, object]) -> list[str]:
    """Version labels of *entity*: 'last' first when present, then vNNN descending; ['last'] when none."""
    return _resolver().available_versions(project_path, entity)


def resolve_import_path(project_path: Path, entity: dict[str, object], version: str = LAST_LABEL) -> dict[str, object]:
    """The file to load for *entity* at *version* ('last' or 'vNNN'): ok, path, ext, exists, error."""
    return _resolver().resolve(project_path, entity, version)


def path_to_tokens(project_path: Path, rel_parts: Sequence[str]) -> dict[str, str]:
    """Entity tokens and version read back from path segments relative to *project_path* (ADR 0097)."""
    return _resolver().path_to_tokens(project_path, rel_parts)


def get_file_info(file_path: Path, project_path: Path, logs_cache: LogsCache | None = None) -> dict[str, object]:
    """The newest modif-log entry of *file_path*, empty values when it has none."""
    return FileBrowser(_read_modif_logs).file_info(file_path, project_path, logs_cache)


def _resolver() -> ImportResolver:
    return ImportResolver(_FluxPublishStore(), _load_tokens, _projects_dir, _CACHE)


def _projects_dir() -> Path:
    return paths.get_projects_dir()


def _load_tokens(project_path: Path) -> TokensDocument:
    return tokens_store.load_tokens(project_path)


def _read_modif_logs(folder: Path) -> list[dict[str, object]]:
    return modif_log.read_logs(folder)


class _FluxPublishStore:
    """The brick's PublishStore over core.publish_store: template folders, vNNN/ and last/ (ADR 0017, 0097)."""

    def publish_folder(self, project_path: Path, file_name: str) -> Path | None:
        return resolve.resolve_publish_path(project_path, file_name)

    def last_extensions(self, folder: Path, base: str) -> list[str]:
        return publish_layout.last_extensions(folder, base)

    def last_target(self, folder: Path, base: str, extension: str) -> Path | None:
        # read_last is untyped legacy code: its answer is narrowed here.
        last = cast("dict[str, Path] | None", last_pointer.read_last(folder, base, extension))  # pyright: ignore[reportUnknownMemberType]
        return None if last is None else last["target"]

    def version_dirs(self, folder: Path) -> list[tuple[int, Path]]:
        return publish_layout.version_dirs(folder)

    def split_published_name(self, name: str) -> tuple[str, str]:
        stem, extension, _role = last_pointer.parse_published_name(name)
        return stem, extension

    def is_listed(self, name: str) -> bool:
        return publish_layout.is_listed(name)

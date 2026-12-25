"""Public door of importer: the only module other code imports from features.importer.

The flux_importer brick resolves which published file a DCC loads for an entity, lists a project's folders and
files for the file browser, and tells which scene imports are behind their publish. This door plugs in what only
FLUX knows, read at each call so test fixtures are followed: the publish store (core.publish_store), the project
tokens (core.tokens_store), the projects folder (core.paths) and the modif logs.

The USD load half (library_import, load_target, usd_probe) stays in this package, inside
the quarantined USD block, until the USD rewrite; this door re-exports it unchanged.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from core import paths, tokens_store
from core.publish_store import live_pointer, modif_log, publish_layout, resolve
from flux_importer import (
    ENTITY_KEYS,
    FileBrowser,
    ImportResolver,
    LogsCache,
    TtlCache,
    list_files_immediate,
    list_folders,
    plan_updates,
    sequence_of_frame,
    source_stamp,
)
from flux_importer import summary as import_update_summary
from flux_naming.constants import LIVE_LABEL

from features.importer.entity_files import find_entity_files
from features.importer.library_import import importer_source_for_file
from features.importer.load_target import load_targets
from features.importer.usd_probe import USD_EXTS, probe_usd, reference_prim_path

__all__ = [
    "ENTITY_KEYS",
    "USD_EXTS",
    "entity_base",
    "find_entity_files",
    "get_available_variants",
    "get_file_info",
    "get_import_tokens",
    "get_project_list",
    "import_update_summary",
    "importer_source_for_file",
    "list_files_immediate",
    "list_folders",
    "load_targets",
    "path_to_tokens",
    "picked_file",
    "plan_updates",
    "probe_usd",
    "reference_prim_path",
    "resolve_import_path",
    "source_stamp",
]

# Where a link writes the number of a frame (printf or Houdini) or of a UDIM tile.
_FILE_NUMBER = re.compile(r"%0?\d*d|\$F\d*|<UDIM>")

# Menu scans of every resolver built here, kept a few seconds (one cache for the whole backend).
_CACHE = TtlCache()


def get_project_list() -> list[str]:
    """Names of all FLUX projects found in the projects folder."""
    return _resolver().project_list()


def picked_file(file: Path) -> dict[str, object]:
    """What to load for a file the artist picked by hand, in the shape of `resolve_import_path`.

    A .link stands for the version it names, and one frame for its whole sequence.
    """
    if file.name.endswith(live_pointer.LINK_SUFFIX):
        target = live_pointer.link_target(file)
        if target is None:
            return {"ok": False, "error": f"La version visée par {file.name} n'existe plus"}
        file = _first_frame(file, target) if target.is_dir() else target

    if not file.exists():
        return {"ok": False, "error": f"Fichier introuvable : {file.name}"}
    return sequence_of_frame(file) or {"ok": True, "path": str(file), "ext": file.suffix.lower(), "exists": True}


def _first_frame(link_file: Path, folder: Path) -> Path:
    """The first frame, or the first UDIM tile, of the files a link names."""
    link = live_pointer.read_link(link_file) or {}
    pattern = str(link.get("pattern", ""))
    files = sorted(folder.glob(_FILE_NUMBER.sub("*", pattern)))
    return files[0] if files else folder / pattern


def get_import_tokens(project_path: Path) -> dict[str, object]:
    """Token sections the importer menus need, plus the tasks of every step."""
    return _resolver().import_tokens(project_path)


def entity_base(project_path: Path, entity: dict[str, object]) -> str:
    """Publish base of *entity*: project_..._step_task_variant (no version); KeyError when refused."""
    return _resolver().entity_base(project_path, entity)


def get_available_variants(project_path: Path, entity: dict[str, object]) -> list[str]:
    """Variant folders on disk for *entity* (step + task), the default variant first."""
    return _resolver().available_variants(project_path, entity)


def resolve_import_path(project_path: Path, entity: dict[str, object], version: str = LIVE_LABEL) -> dict[str, object]:
    """The file to load for *entity* at *version* ('live' or 'vNNN'): ok, path, ext, exists, error."""
    return _resolver().resolve(project_path, entity, version)


def path_to_tokens(project_path: Path, rel_parts: Sequence[str]) -> dict[str, str]:
    """Entity tokens and version read back from path segments relative to *project_path*."""
    return _resolver().path_to_tokens(project_path, rel_parts)


def get_file_info(file_path: Path, project_path: Path, logs_cache: LogsCache | None = None) -> dict[str, object]:
    """The newest modif-log entry of *file_path*, empty values when it has none."""
    return FileBrowser(modif_log.read_logs).file_info(file_path, project_path, logs_cache)


def _resolver() -> ImportResolver:
    return ImportResolver(_FluxPublishStore(), tokens_store.load_tokens, paths.get_projects_dir, _CACHE)


class _FluxPublishStore:
    """The brick's PublishStore over core.publish_store: template folders, vNNN/ and live/."""

    def publish_folder(self, project_path: Path, file_name: str) -> Path | None:
        return resolve.resolve_publish_path(project_path, file_name)

    def live_extensions(self, folder: Path, base: str) -> list[str]:
        return publish_layout.live_extensions(folder, base)

    def live_target(self, folder: Path, base: str, extension: str) -> Path | None:
        live = live_pointer.read_live(folder, base, extension)
        return None if live is None else live["target"]

    def version_dirs(self, folder: Path) -> list[tuple[int, Path]]:
        return publish_layout.version_dirs(folder)

    def split_published_name(self, name: str) -> tuple[str, str]:
        stem, extension, _role = live_pointer.parse_published_name(name)
        return stem, extension

    def is_listed(self, name: str) -> bool:
        return publish_layout.is_listed(name)

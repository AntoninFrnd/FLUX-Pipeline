"""Public door of production: the only module other code imports from features.production.

The engine is the flux_production brick (bricks/flux_production): the planning of a project (production.json),
reconcile with the publishes and the disk, the entity folders and their ARCHIVE, locks, renames, /ref media and
the auto edit export. This door plugs into it what only the FLUX backend knows: the metadata repository (JSON or
SQLite), the token store, the modif logs, the folder manager, the setup-folder routing and the current user.

Every service is built at each call, from the modules of that moment, so a test that patches core.* (or a
function of this door) is followed. The function names are the ones callers used before the brick existed;
features.production.<module>:<function> references of old Flows are rewritten to this door (MOVED_MODULES).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from core import config, project_setup, tokens_store
from core.publish_store import modif_log
from core.repository_factory import get_repository
from flux_production import (
    ARCHIVED_KEY,
    LOCK_KEY,
    SCHEMA_VERSION,
    DiskSync,
    Document,
    DocumentStore,
    EntityArchive,
    LockedError,
    Plannings,
    RefMedia,
    Renaming,
    StaleProductionError,
    Tokens,
    add_asset,
    add_known_task,
    add_sequence,
    add_shot,
    add_shot_retake_comment,
    add_step,
    default_schema,
    ensure_unlocked,
    find_sequence,
    find_shot,
    inspect_folder,
    is_archived,
    keep_all_records,
    keep_archived_out,
    keep_locked,
    lock_of,
    parse_publish_event,
    reconcile,
    remove_entity,
    rename_in_production,
    row_steps,
    scan_cache,
    scan_project_assets,
    scan_project_shots,
    set_lock,
    update_step_detail,
    version_of,
)
from flux_production import archive_destination as archive_destination_of
from flux_production import archive_label as archive_label_of
from flux_production import export_montage as export_montage_of

__all__ = [
    "ARCHIVED_KEY",
    "LOCK_KEY",
    "SCHEMA_VERSION",
    "LockedError",
    "StaleProductionError",
    "add_asset",
    "add_known_task",
    "add_sequence",
    "add_shot",
    "add_shot_retake_comment",
    "add_step",
    "archive_destination",
    "archive_folder",
    "archive_label",
    "cached_production_read",
    "default_schema",
    "delete_seq_shot",
    "drop_tokens_under",
    "ensure_unlocked",
    "export_montage",
    "find_sequence",
    "find_shot",
    "inspect_folder",
    "invalidate_scan_cache",
    "is_archived",
    "keep_all_records",
    "keep_archived_out",
    "keep_locked",
    "load_production",
    "lock_of",
    "parse_publish_event",
    "prune_absent_auto",
    "reconcile",
    "ref_media",
    "remove_entity",
    "rename_blockers",
    "rename_in_production",
    "rename_on_disk",
    "resolve_entity_rel",
    "row_steps",
    "save_production",
    "save_production_if",
    "scan_project_assets",
    "scan_project_shots",
    "set_lock",
    "sync_production_to_disk",
    "update_step_detail",
    "version_of",
]


class FluxTokens:
    """The project tokens through core.tokens_store (tokens.json in the metadata repository)."""

    def load(self, project_path: Path) -> Tokens:
        """The tokens of *project_path*, defaults when absent."""
        return tokens_store.load_tokens(project_path)

    def save(self, project_path: Path, tokens: Tokens) -> bool:
        """Write the whole token book."""
        return bool(tokens_store.save_tokens(project_path, tokens))

    def add(self, project_path: Path, section: str, value: str, attach: object = None) -> bool:
        """Add *value* to *section* (*attach*: the episode of a sequence, the type of a name)."""
        return bool(tokens_store.add_token(project_path, section, value, attach))


class FluxModifLog:
    """The modif_logs.json of a folder, through core.publish_store."""

    def append(self, folder: Path, name: str, version: str, modification: str, user: str) -> bool:
        """Append one entry."""
        return bool(modif_log.append_log(folder, name, version, modification, user))

    def read(self, folder: Path) -> list[dict[str, Any]]:
        """Every entry, newest first."""
        return modif_log.read_logs(folder)


def _folder_manager() -> ModuleType:
    # Loaded at call time: folder_manager pulls the launcher (hython render scene), which the notify
    # bot actions must never load just by importing this door (tests/notify/test_no_render_path).
    from features.folder_manager import api  # noqa: PLC0415  launcher stays out of the bot path

    return api


class FluxFolders:
    """The folder manager of FLUX (features.folder_manager), loaded at each call."""

    def create_asset(self, project_path: Path, type_: str, name: str) -> Path:
        """Create an asset root; ValueError for an unknown type or a name of another type."""
        return _folder_manager().create_asset(project_path, type_, name)

    def update_sequence(
        self, project_path: Path, seq_number: int, shots: list[dict[str, Any]], seq_label: str, counts: dict[str, int]
    ) -> Path:
        """Ensure a sequence, its shots and their step / task folders exist (create-only)."""
        return _folder_manager().update_sequence(project_path, seq_number, shots, seq_label=seq_label, counts=counts)

    def create_shot(
        self, project_path: Path, seq_number: int, shot_number: int, seq_label: str, shot_label: str
    ) -> Path:
        """Create a shot folder with its step folders."""
        return _folder_manager().create_shot(
            project_path, seq_number, shot_number, seq_label=seq_label, shot_label=shot_label
        )

    def ensure_shot_base(self, project_path: Path, seq: str, shot: str) -> None:
        """Create the base folders of a shot when missing."""
        _folder_manager().ensure_shot_base(project_path, seq, shot)

    def render_scene_base(self, project_path: Path, seq: str) -> Path:
        """The render scene path of *seq*, without extension."""
        return _folder_manager().render_scene_base(project_path, seq)

    def find_render_scene(self, project_path: Path, seq: str) -> Path | None:
        """The render scene of *seq*, None when not made yet."""
        return _folder_manager().find_render_scene(project_path, seq)

    def build_render_scene_later(self, project_path: Path, seq: str) -> None:
        """Build the render scene of a new sequence in the background (hython)."""
        _folder_manager().create_sequence_render_scene_async(project_path, seq)


# ── planning ──────────────────────────────────────────────────────────────────


def load_production(project_name: str) -> Document:
    """The planning of *project_name*, or the default schema."""
    return _plannings().load(project_name)


def save_production(project_name: str, data: Document) -> bool:
    """Write the planning atomically; True on success."""
    return _plannings().save(project_name, data)


def save_production_if(project_name: str, data: Document, base_version: str | None) -> str | None:
    """save_production only when the store still is at *base_version*; raises StaleProductionError."""
    return _plannings().save_if(project_name, data, base_version)


async def cached_production_read(project: str, compute: Callable[[], Awaitable[Document]]) -> tuple[Document, str]:
    """(result, etag) of the production read of *project*, single-flight with a short cache."""
    return await scan_cache.get(project, compute)


def invalidate_scan_cache() -> None:
    """Drop the cached production reads (called after any mutating request)."""
    scan_cache.invalidate_all()


# ── entity folders and archive ────────────────────────────────────────────────


def resolve_entity_rel(
    project_path: Path, kind: str, type_: str = "", name: str = "", seq: str = "", shot: str = ""
) -> str | None:
    """Project-relative folder of a planning entity (*kind* asset, seq or shot), or None."""
    return _archive().resolve_entity_rel(project_path, kind, type_, name, seq, shot)


def archive_label(user: str | None = None, when: datetime | None = None) -> str:
    """Folder name of an archive: the day and the artist (the current user when not given)."""
    return archive_label_of(_user_or_current(user), when)


def archive_destination(project_path: Path, rel: str, user: str | None = None) -> Path | None:
    """Where archive_folder would move <project>/<rel> today, None when it would refuse. Moves nothing."""
    return archive_destination_of(project_path, rel, _user_or_current(user))


def archive_folder(project_path: Path, rel: str, user: str | None = None) -> str:
    """Move <project>/<rel> into <project>/ARCHIVE/<date>_<user>/<rel>; return the archived rel path."""
    return EntityArchive(FluxTokens(), _user_or_current(user)).archive_folder(project_path, rel)


def drop_tokens_under(project_path: Path, rel: str) -> list[str]:
    """Remove the tokens whose folder is *rel* or inside it, after an archive."""
    return _archive().drop_tokens_under(project_path, rel)


def prune_absent_auto(project_path: Path, production: Document) -> int:
    """Drop the auto-adopted entities whose folder is gone from disk."""
    return _archive().prune_absent_auto(project_path, production)


def delete_seq_shot(project_path: Path, production: Document, kind: str, seq: str, shot: str = "") -> dict[str, Any]:
    """Archive a sequence / shot folder, drop its tokens and remove it from *production* (the caller saves)."""
    return _archive().delete_seq_shot(project_path, production, kind, seq, shot)


def sync_production_to_disk(project_path: Path, production: Document) -> dict[str, int]:
    """Create-only mirror of the planning on disk; returns the folders created."""
    return DiskSync(FluxFolders()).sync_production_to_disk(project_path, production)


# ── rename ────────────────────────────────────────────────────────────────────


def rename_blockers(project_path: Path, kind: str, seq: str, shot: str = "") -> list[str]:
    """Artist files that forbid renaming a sequence / shot, empty when it is safe."""
    return _renaming().blockers(project_path, kind, seq, shot)


def rename_on_disk(project_path: Path, kind: str, seq: str, shot: str, new: str) -> dict[str, Any]:
    """Disk half of a rename, after production.json holds the new name."""
    return _renaming().rename_on_disk(project_path, kind, seq, shot, new)


# ── /ref media and auto edit ──────────────────────────────────────────────────


def ref_media() -> RefMedia:
    """The /ref zones of the projects (deposit, versions, previews, streaming)."""
    return RefMedia(FluxTokens(), FluxModifLog(), project_setup.resolve_project_rel)


def export_montage(
    project_path: Path,
    clips: list[dict[str, Any]],
    fps: float,
    dest_dir: str,
    name: str,
    mov: bool = True,
    folder: bool = True,
) -> dict[str, Any]:
    """Export the Timeline auto edit: media + .otio + .edl and / or one H.264 .mov."""
    return export_montage_of(ref_media(), project_path, clips, fps, dest_dir, name, mov, folder)


def _plannings() -> Plannings:
    store: DocumentStore = get_repository()
    return Plannings(store)


def _archive() -> EntityArchive:
    return EntityArchive(FluxTokens(), _user_or_current(None))


def _renaming() -> Renaming:
    return Renaming(FluxTokens(), FluxFolders(), _archive())


def _user_or_current(user: str | None) -> str:
    """*user*, else the current FLUX user; "" without config (the archive is still made)."""
    if user is not None:
        return user
    try:
        return config.get_current_user() or ""
    except Exception:  # noqa: BLE001  no config yet: still archive, as an unknown artist
        return ""

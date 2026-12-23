"""Inspect and ARCHIVE the folder of a planning entity.

Deleting a sequence / shot / asset must never hard-delete data: the entity's folder is MOVED into a
per-project archive, so it stays recoverable (and versions / syncs with the rest of the project):

    <project>/ARCHIVE/<YYYY-MM-DD>_<ARTIST>/<original rel path>/...   (2026-09-28)

SAFEGUARD CONTRACT: the only destructive call here is one rename of a resolved entity folder into
<project>/ARCHIVE. Guards refuse to move the project root, the ARCHIVE folder itself, anything outside the
project, or a missing path. A move is never a delete: the bytes survive under ARCHIVE.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from flux_runtime.files import held_file, path_exists_safe
from flux_runtime.logs import get_logger

from flux_production.core.entity_paths import normalize_rel

# Project-level archive root (distinct from config/archive used for activity logs).
ARCHIVE_ROOT = "ARCHIVE"
UNKNOWN_ARTIST = "INCONNU"
_NOT_IN_A_FOLDER_NAME = re.compile(r"[^A-Za-z0-9_-]+")

log = get_logger(__name__)


def is_inside(child: Path, parent: Path) -> bool:
    """True when *child* is *parent* or below it."""
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def safe_entity_dir(project_path: Path, rel: str) -> Path | None:
    """<project>/<rel> resolved, or None when it is not a real in-project subfolder.

    Never the project root, never the ARCHIVE tree.
    """
    rel = normalize_rel(rel)
    if not rel:
        return None

    project = project_path.resolve()
    target = (project_path / rel).resolve()
    if target == project or not is_inside(target, project):
        return None
    if is_inside(target, project / ARCHIVE_ROOT):
        return None
    return target


def inspect_folder(project_path: Path, rel: str, count: bool = True) -> dict[str, Any]:
    """{rel_path, exists, file_count} of an entity folder.

    count=False skips the recursive walk (file_count stays 0): enough to navigate to the folder, and cheap on
    big shot folders.
    """
    target = safe_entity_dir(project_path, rel)
    if target is None:
        return {"rel_path": normalize_rel(rel), "exists": False, "file_count": 0}

    exists = path_exists_safe(target)
    return {
        "rel_path": normalize_rel(rel),
        "exists": exists,
        "file_count": count_files(target) if exists and count else 0,
    }


def count_files(folder: Path) -> int:
    """Files below *folder*, recursively (0 when missing). Best effort."""
    if not path_exists_safe(folder):
        return 0

    total = 0
    try:
        for path in folder.rglob("*"):
            if path.is_file():
                total += 1
    except OSError:
        pass
    return total


def archive_label(user: str, when: datetime | None = None) -> str:
    """Folder name of an archive: the day and the artist who deleted, e.g. ``2026-09-28_ADAM``."""
    artist = _NOT_IN_A_FOLDER_NAME.sub("_", (user or "").strip()).strip("_").upper() or UNKNOWN_ARTIST
    return f"{(when or datetime.now()).strftime('%Y-%m-%d')}_{artist}"


def archive_destination(project_path: Path, rel: str, user: str) -> Path | None:
    """Where archive_folder would move <project>/<rel> today, None when it would refuse. Moves nothing."""
    if safe_entity_dir(project_path, rel) is None:
        return None
    return project_path / ARCHIVE_ROOT / archive_label(user) / rel


def archive_folder(project_path: Path, rel: str, user: str) -> str:
    """Move <project>/<rel> into <project>/ARCHIVE/<YYYY-MM-DD>_<USER>/<rel>; return the archived rel path.

    Raises ValueError when *rel* is not an in-project entity folder, FileNotFoundError when it does not exist,
    PermissionError when a software holds a file of it: nothing has moved then.
    """
    target = safe_entity_dir(project_path, rel)
    if target is None:
        raise ValueError(f"Refus d'archiver un chemin hors périmètre : {rel!r}")
    if not path_exists_safe(target):
        raise FileNotFoundError(f"Dossier introuvable : {rel}")

    destination = _free_destination(project_path, normalize_rel(rel), archive_label(user))
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        # A rename moves everything or nothing. shutil.move would copy then delete when a file is held, and leave
        # half of the folder on each side.
        target.rename(destination)
    except PermissionError as exc:
        held = held_file(target)
        opened = f"{held.relative_to(target).as_posix()} est ouvert" if held else "un de ses fichiers est ouvert"
        raise PermissionError(
            f"{target.name} n'a pas bougé : {opened} dans un logiciel. Ferme-le puis recommence."
        ) from exc

    archived_rel = normalize_rel(str(destination.relative_to(project_path)))
    log.info("Archived %s -> %s", rel, archived_rel)
    return archived_rel


def _free_destination(project_path: Path, rel: str, label: str) -> Path:
    """The archive path of *rel*; the same folder archived twice the same day by the same artist gets _2, _3..."""
    destination = project_path / ARCHIVE_ROOT / label / rel
    if not destination.exists():
        return destination

    suffix = 2
    while (project_path / ARCHIVE_ROOT / f"{label}_{suffix}" / rel).exists():
        suffix += 1
    return project_path / ARCHIVE_ROOT / f"{label}_{suffix}" / rel

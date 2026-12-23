"""Cleaner of the Houdini backups of FLUX Work (ADR 0090 point 8, ADR 0092).

Only two kinds of files are ever touched, never a ``wNNN`` version nor a publish:

* Houdini backups inside a FLUX Work task folder (``<dept>/work/houdini/<TASK>/``): the scene files of its
  ``backup/`` subfolder and the ``*_bak*`` scenes next to the versions (Houdini "Save with backup":
  ``w003_bak1.hip``);
* the FLUX autosave copies of this machine (``%LOCALAPPDATA%/FLUX/houdini_autosave``) of the project, ``a0`` / ``a1``
  / ``a2`` per work.

Rule: a file older than N days (advanced setting ``houdini_backup_keep_days``, default 14, 0 = cleaner off) is
deleted, except the newest file of its scene, always kept. Deletion is final (no undo, these are copies): ``scan``
lists, the user (or a supervisor from the 13h / 18h panel) validates, ``apply`` deletes the validated ids that a
fresh scan still lists and writes a journal in ``<project>/.flux_cleanup/houdini_backups/``.

``scan`` finds the task folders in the pipeline index when the pipe plugs one in (ADR 0093), else by walking the
project; the files themselves are always listed live. ``apply`` deletes, so it never reads the index: it walks.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from pathlib import Path
from typing import cast

from flux_runtime.logs import get_logger

from flux_work.core.ports import Document, IndexedDirs
from flux_work.infrastructure import autosave, work_store

log = get_logger(__name__)

ENV_DAYS = "FLUX_HOUDINI_BACKUP_KEEP_DAYS"
DEFAULT_DAYS = 14
MAX_DAYS = 365
JOURNAL_DIR = (".flux_cleanup", "houdini_backups")
BACKUP_SUBDIR = "backup"

_SKIP_DIRS = {".flux_cleanup", "_backup_flux", ".git", "node_modules"}
_BAK_RE = re.compile(r"^(?P<scene>.+?)_bak\d*$", re.IGNORECASE)
_VERSION_RE = re.compile(r"^w\d{3,}$", re.IGNORECASE)
_WORK_FOLDER = (work_store.WORK_DIR, "houdini")
# <project>/user/<ARTIST> belongs to the artists (flux_naming ARTISTS_DIR): nothing there is ever listed.
_ARTISTS_DIR = "user"
_HIP_EXTS = tuple(ext.lower() for ext in work_store.HIP_EXTS)
_DAY_S = 86400.0
# An index entry of a task folder has at least <...>/work/houdini/<TASK>.
_MIN_TASK_PARTS = 3

# (group, scene) -> [(id, path)] of the files of one scene.
Groups = dict[tuple[str, str], list[tuple[str, Path]]]


def keep_days() -> int:
    """Age in days past which a backup goes; 0 = cleaner off."""
    raw = os.environ.get(ENV_DAYS)
    if raw is None or not raw.strip():
        return DEFAULT_DAYS
    try:
        return max(0, min(MAX_DAYS, int(float(raw))))
    except ValueError:
        return DEFAULT_DAYS


def scan(
    project_path: str | Path,
    project_name: str,
    *,
    days: int | None = None,
    now: float | None = None,
    root: str | Path | None = None,
    indexed_dirs: IndexedDirs | None = None,
) -> Document:
    """What the cleaner would delete in the project and this machine's autosaves."""
    days = keep_days() if days is None else days
    if days <= 0:
        return {"enabled": False, "days": 0, "items": [], "kept": 0, "total_size": 0}

    project = Path(project_path)
    autosaves = Path(root) if root is not None else autosave.autosave_root()
    clock = time.time() if now is None else now
    items, kept = _plan(project, project_name, days, clock, autosaves, indexed_dirs)
    total = _total_size(items)
    return {"enabled": True, "days": days, "items": items, "kept": kept, "total_size": total}


def apply(
    project_path: str | Path,
    project_name: str,
    ids: list[str],
    *,
    days: int | None = None,
    now: float | None = None,
    root: str | Path | None = None,
) -> Document:
    """Delete the picked ids that a fresh scan still lists (final); write the journal."""
    project = Path(project_path)
    autosaves = Path(root) if root is not None else autosave.autosave_root()
    fresh = scan(project, project_name, days=days, now=now, root=autosaves)
    allowed = {str(item["id"]): item for item in _items(fresh)}
    deleted: list[Document] = []
    errors: list[str] = []

    for file_id in dict.fromkeys(ids):
        item = allowed.get(file_id)
        if item is None:
            errors.append(f"{file_id[2:]} : plus a nettoyer, garde")
            continue
        try:
            _resolve(project, autosaves, file_id).unlink()
        except FileNotFoundError:
            continue
        except OSError as exc:
            errors.append(f"{item['path']} : {exc}")
            continue
        deleted.append({"where": item["where"], "path": item["path"], "size": item["size"]})

    journal = _write_journal(project, fresh["days"], deleted, errors) if deleted else ""
    freed = _total_size(deleted)
    log.info("Houdini backups %s: %d deleted (%d bytes), %d error(s)", project_name, len(deleted), freed, len(errors))
    return {"deleted": len(deleted), "freed": freed, "errors": errors, "journal": journal}


def backup_scene(path: Path, in_backup_dir: bool) -> str | None:
    """Scene a backup file belongs to (``w003`` for ``w003_bak2.hip``), None = not a backup.

    A version name (``w003.hip``) is never a backup, even in ``backup/``.
    """
    if path.suffix.lower() not in _HIP_EXTS:
        return None
    stem = path.stem
    if _VERSION_RE.match(stem):
        return None
    match = _BAK_RE.match(stem)
    if match:
        return match.group("scene")
    return stem if in_backup_dir else None


# ── where the backups are ─────────────────────────────────────────────────────


def _task_dirs(project: Path, indexed_dirs: IndexedDirs | None) -> Iterator[Path]:
    """FLUX Work task folders of the project (``.../work/houdini/<TASK>``)."""
    dirs = indexed_dirs(project) if indexed_dirs is not None else None
    if dirs is not None:
        yield from _indexed_task_dirs(project, dirs)
        return

    for dirpath, dirnames, _files in os.walk(project):
        here = Path(dirpath)
        if here == project and _ARTISTS_DIR in dirnames:
            dirnames.remove(_ARTISTS_DIR)
        if here.name.lower() == _WORK_FOLDER[1] and here.parent.name.lower() == _WORK_FOLDER[0]:
            for name in dirnames:
                yield here / name
            dirnames[:] = []
            continue
        kept_names: list[str] = []
        for name in dirnames:
            if not _is_skipped_dir(name):
                kept_names.append(name)
        dirnames[:] = kept_names


def _is_skipped_dir(name: str) -> bool:
    """Folders a scan never enters: the skipped names and every hidden folder."""
    return name in _SKIP_DIRS or name.startswith(".")


def _is_unsafe_part(part: str) -> bool:
    """A path segment that would leave the project (empty, dots, a separator or a drive)."""
    return part in ("", ".", "..") or "\\" in part or ":" in part


def _total_size(entries: Iterable[Mapping[str, object]]) -> int:
    """Sum of the "size" of the listed backups, in bytes."""
    total = 0
    for entry in entries:
        total += int(str(entry["size"]))
    return total


def _indexed_task_dirs(project: Path, dirs: list[str]) -> Iterator[Path]:
    """Task folders among the index *dirs* that still exist, same rules as the walk."""
    for relative in dirs:
        parts = relative.split("/")
        # Never leave the project.
        if len(parts) < _MIN_TASK_PARTS or any(_is_unsafe_part(part) for part in parts):
            continue
        lower = [part.lower() for part in parts]
        if lower[0] == _ARTISTS_DIR:
            continue
        first = next((i for i in range(len(parts) - 1) if tuple(lower[i : i + 2]) == _WORK_FOLDER), None)
        if first != len(parts) - _MIN_TASK_PARTS:
            continue
        if any(_is_skipped_dir(part) for part in parts[:-1]):
            continue
        task = project.joinpath(*parts)
        if task.is_dir():
            yield task


def _project_candidates(project: Path, indexed_dirs: IndexedDirs | None) -> Groups:
    """(group, scene) -> [(id, path)] of the Houdini backups in the work folders."""
    groups: Groups = {}
    for task in _task_dirs(project, indexed_dirs):
        for folder, in_backup in ((task, False), (task / BACKUP_SUBDIR, True)):
            if not folder.is_dir():
                continue
            for path in folder.iterdir():
                if not path.is_file():
                    continue
                scene = backup_scene(path, in_backup)
                if scene is None:
                    continue
                relative = path.relative_to(project).as_posix()
                groups.setdefault((task.as_posix(), scene.lower()), []).append((f"p|{relative}", path))
    return groups


def _autosave_candidates(project_name: str, root: Path) -> Groups:
    """(group, scene) -> [(id, path)] of this machine's autosave copies of the project."""
    groups: Groups = {}
    if not root.is_dir():
        return groups
    prefix = autosave.scene_key(project_name, "", "", "").split("__")[0] + "__"
    for directory in root.iterdir():
        if not directory.is_dir() or not directory.name.startswith(prefix):
            continue
        for path, _mtime in autosave.list_autosaves(directory):
            groups.setdefault((directory.name, "autosave"), []).append((f"a|{directory.name}/{path.name}", path))
    return groups


# ── what goes ─────────────────────────────────────────────────────────────────


def _plan(
    project: Path, project_name: str, days: int, now: float, root: Path, indexed_dirs: IndexedDirs | None
) -> tuple[list[Document], int]:
    """Files to delete (oldest first) and the number of backups kept."""
    items: list[Document] = []
    kept = 0
    limit = now - days * _DAY_S
    sources = (
        ("projet", _project_candidates(project, indexed_dirs)),
        ("autosave", _autosave_candidates(project_name, root)),
    )
    for where, groups in sources:
        for (_group, scene), files in groups.items():
            stats = [(file_id, path, stat) for file_id, path in files if (stat := _stat(path)) is not None]
            if not stats:
                continue
            stats.sort(key=lambda entry: entry[2][0], reverse=True)
            kept += 1  # the newest of a scene always stays
            for file_id, path, (mtime, size) in stats[1:]:
                if mtime >= limit:
                    kept += 1
                    continue
                items.append(
                    {
                        "id": file_id,
                        "where": where,
                        "scene": scene,
                        "name": path.name,
                        "path": file_id[2:],
                        "size": size,
                        "mtime": mtime,
                        "age_days": int((now - mtime) // _DAY_S),
                    }
                )
    items.sort(key=lambda item: float(str(item["mtime"])))
    return items, kept


def _stat(path: Path) -> tuple[float, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime, stat.st_size


def _items(scan_result: Document) -> list[Document]:
    items = scan_result["items"]
    if not isinstance(items, list):
        return []
    return [cast("Document", item) for item in cast("list[object]", items) if isinstance(item, dict)]


def _resolve(project: Path, root: Path, file_id: str) -> Path:
    kind, _, relative = file_id.partition("|")
    return (project if kind == "p" else root) / relative


def _write_journal(project: Path, days: object, deleted: list[Document], errors: list[str]) -> str:
    """Write the journal of a deletion; its name, "" when it could not be written (error added)."""
    journal = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = project.joinpath(*JOURNAL_DIR)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        content = json.dumps({"days": days, "deleted": deleted}, indent=1)
        (folder / f"{journal}.json").write_text(content, encoding="utf-8")
    except OSError as exc:
        errors.append(f"journal non ecrit : {exc}")
        return ""
    return journal

"""Generic file browsing restricted to DOSSIER_PROJETS."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from core.paths import get_project_path, get_projects_dir, is_subpath
from core.project_setup import SETUP_FILES, is_setup_rel
from fastapi import APIRouter, Depends, HTTPException
from features.importer.api import LogsCache, get_file_info, list_files_immediate, list_folders
from flux_runtime.logs import get_logger

log = get_logger(__name__)


def _check_on_project(project_name: str) -> None:
    from features.roles import api as roles_api  # noqa: PLC0415 - loaded on use

    if not roles_api.is_on_project(project_name):
        raise HTTPException(status_code=403, detail=f"Tu n'es pas sur le projet {project_name}")


# Every route here reads the files of one project.
router = APIRouter(dependencies=[Depends(_check_on_project)])


# B3 (2026-09-28): folder listings cached by the folder's own mtime. Adding, removing
# or renaming an entry changes it (NTFS and ext4), so a hit is never stale for names;
# one stat replaces the full listing (slow on OneDrive / network shares).
_LIST_CACHE: dict[Path, tuple[int, list[str], list[Path]]] = {}
_LIST_CACHE_MAX = 512


def _list_dir_cached(project_path: Path, subpath: str, target: Path) -> tuple[list[str], list[Path]]:
    try:
        mtime = target.stat().st_mtime_ns
    except OSError:
        return list_folders(project_path, subpath), list_files_immediate(target)
    hit = _LIST_CACHE.get(target)
    if hit and hit[0] == mtime:
        return list(hit[1]), list(hit[2])
    folders = list_folders(project_path, subpath)
    files = list_files_immediate(target)
    if len(_LIST_CACHE) >= _LIST_CACHE_MAX:
        _LIST_CACHE.clear()
    _LIST_CACHE[target] = (mtime, folders, files)
    return list(folders), list(files)


def _filter_setup(
    project: Path, target: Path, folders: list[str], files: list[Path], setup: bool
) -> tuple[list[str], list[Path]]:
    """Hide (default) or reveal the project setup entries (core.project_setup)."""
    rel = target.relative_to(project).as_posix() if target != project else ""
    if not setup:
        if rel:
            return folders, files
        return ([n for n in folders if not is_setup_rel(n)], [f for f in files if not is_setup_rel(f.name)])
    if rel and not is_setup_rel(rel):
        return folders, files
    # The listing hides every .json: add back the setup ones (all of them inside _flux_setup/).
    extra: list[Path] = []
    try:
        for found in target.glob("*.json"):
            if found.is_file() and (rel or found.name in SETUP_FILES):
                extra.append(found)
    except OSError:
        extra = []
    known = {Path(f).name for f in files}
    return folders, [*files, *sorted((p for p in extra if p.name not in known), key=lambda p: p.name.lower())]


@router.get("/projects/{project_name}/browse")
async def browse_project(project_name: str, subpath: str = "", setup: bool = False) -> dict[str, Any]:
    """Browse files inside a project folder. *setup* (Folder Manager "Setup files" box):
    also list _flux_setup/ and the FLUX JSON files; hidden otherwise."""
    project_path = get_project_path(project_name)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")

    # Security S5: the project must be a direct child of the projects dir (no "..")
    # and the browsed folder must stay inside the project.
    if project_path.resolve().parent != get_projects_dir().resolve():
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    target = (project_path / subpath).resolve() if subpath else project_path.resolve()
    if not is_subpath(target, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    loop = asyncio.get_running_loop()
    folder_names, all_files = await loop.run_in_executor(None, lambda: _list_dir_cached(project_path, subpath, target))
    folder_names, all_files = _filter_setup(project_path.resolve(), target, folder_names, all_files, setup)
    # One modif_logs.json parse per folder (was one per file), off the event loop.
    logs_cache: LogsCache = {}
    files_info = await loop.run_in_executor(None, lambda: [get_file_info(f, target, logs_cache) for f in all_files])

    parent = project_path / subpath if subpath else project_path
    return {
        "path": str(target),
        "folders": [{"name": n, "path": str(parent / n)} for n in folder_names],
        "files": files_info,
    }


@router.get("/projects/{project_name}/publish-note")
async def publish_note(project_name: str, rel_path: str) -> dict[str, Any]:
    """Note of a published file (N7): latest entry of its version + history, from modif_logs.json."""
    # Imported here: the publisher loads USD, too heavy for the router import.
    from features.publisher import api as publisher_api  # noqa: PLC0415

    project_path = get_project_path(project_name)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    target = (project_path / rel_path).resolve()
    if not is_subpath(target, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: publisher_api.publish_notes(project_path, rel_path))


@router.get("/projects/{project_name}/file-log")
async def get_file_log(project_name: str, rel_path: str) -> dict[str, Any]:
    """Raw modif_logs.json entries for a file, plus the folder's whole log."""
    # Imported here: the publisher loads USD, too heavy for the router import.
    from features.publisher import api as publisher_api  # noqa: PLC0415

    project_path = get_project_path(project_name)
    if not project_path.exists():
        raise HTTPException(status_code=404, detail=f"Projet introuvable : {project_name}")
    target = (project_path / rel_path).resolve()
    if not is_subpath(target, project_path.resolve()):
        raise HTTPException(status_code=403, detail="Chemin non autorisé")
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: publisher_api.file_log(project_path, rel_path))

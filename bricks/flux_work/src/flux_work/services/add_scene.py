"""Add a scene file as the next version of a work: the file is copied, never moved, and no version is overwritten."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_work.core.ports import Document
from flux_work.core.work_ref import WorkRef
from flux_work.infrastructure import work_store

log = get_logger(__name__)

# Written beside a Houdini scene that is frozen on its USD versions (backend/dcc/houdini/usd_versions.py).
USD_VERSIONS_SUFFIX = ".usd_versions.json"


def add_scene(
    folder: Path,
    ref: WorkRef,
    source: Path,
    *,
    author: str,
    host: str,
    based_on: str = "",
    comment: str = "",
    software_version: str = "",
    license: str = "",
    category: str = "",
) -> Document:
    """The manifest of the new version. A copy that fails leaves nothing behind."""
    if not source.is_file():
        raise work_store.WorkError(f"Fichier introuvable : {source}")
    reserved = work_store.reserve_version(
        folder,
        ref,
        author=author,
        host=host,
        based_on=based_on,
        comment=comment,
        software_version=software_version,
        license=license,
        category=category,
        ext=source.suffix,
    )
    version = str(reserved["version"])

    try:
        shutil.copyfile(source, str(reserved["scene"]))
        added = work_store.commit_version(folder, version)
    except (OSError, work_store.WorkError) as exc:
        work_store.abort_version(folder, version)
        raise work_store.WorkError(f"Copie de {source.name} impossible : {exc}") from exc

    _copy_usd_versions(source, Path(str(added["scene"])))
    log.info("Work scene added: %s from %s by %s", added["scene"], source, author)
    return added


def _copy_usd_versions(source: Path, scene: Path) -> None:
    """Keep the copy of a frozen scene on the same USD versions; they are written from the folder of the scene."""
    frozen = source.with_name(source.name + USD_VERSIONS_SUFFIX)
    if not frozen.is_file():
        return

    def from_scene(file: str) -> str:
        return Path(os.path.relpath(source.parent / file, scene.parent)).as_posix()

    try:
        pins = json.loads(frozen.read_text(encoding="utf-8"))["pins"]
        moved = {from_scene(live): from_scene(version) for live, version in pins.items()}
        copy = scene.with_name(scene.name + USD_VERSIONS_SUFFIX)
        copy.write_text(json.dumps({"pins": moved}, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        # The scene itself is safe: it opens on the live versions.
        log.warning("USD versions of %s not copied: %s", source, exc)

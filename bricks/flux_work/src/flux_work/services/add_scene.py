"""Add a scene file as the next version of a work: the file is copied, never moved, and no version is overwritten."""

from __future__ import annotations

import shutil
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_work.core.ports import Document
from flux_work.core.work_ref import WorkRef
from flux_work.infrastructure import work_store

log = get_logger(__name__)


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

    log.info("Work scene added: %s from %s by %s", added["scene"], source, author)
    return added

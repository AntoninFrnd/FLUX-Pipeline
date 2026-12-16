"""HDA files on disk: recognise a FLUX HDA, copy a set of them, purge the backups Houdini writes."""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterable, Sequence
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_shelves.core.hda_builds import FLUX_TYPE_MARK

# A FLUX node type name sits in the first bytes of the file.
HEADER_BYTES = 256 * 1024

log = get_logger(__name__)


def is_flux_hda(path: Path) -> bool:
    """True for a flux_*.hda file whose definitions are FLUX node types (an artist's flux_ named tool is not)."""
    if not path.is_file():
        return False
    if not path.name.lower().startswith("flux_") or path.suffix.lower() != ".hda":
        return False
    try:
        with path.open("rb") as handle:
            return FLUX_TYPE_MARK in handle.read(HEADER_BYTES)
    except OSError:
        return False


def same_path(path: Path) -> str:
    """*path* in a form two spellings of one file share (case, separators, relative parts)."""
    return os.path.normcase(os.path.abspath(str(path)))


def copy_files(source: Path, names: Iterable[str], destination: Path) -> None:
    """Copy the files *names* of *source* into *destination*, created when missing; raises OSError."""
    destination.mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.copy2(source / name, destination / name)


def purge_hda_backups(folders: Sequence[Path]) -> int:
    """Delete the backup/flux_*_bak*.hda copies Houdini writes at each save over a FLUX HDA.

    Other studios' backups are left alone; an emptied backup folder is removed. Returns the number of files.
    """
    removed = 0
    for folder in folders:
        backup = Path(folder) / "backup"
        if not backup.is_dir():
            continue

        for copy in backup.glob("flux_*_bak*.hda"):
            try:
                copy.unlink()
                removed += 1
            except OSError as exc:
                log.debug("HDA backup not removed %s: %s", copy, exc)

        remove_if_empty(backup)

    if removed:
        log.info("Removed %d Houdini HDA backup file(s)", removed)
    return removed


def remove_if_empty(folder: Path) -> None:
    """Remove *folder* when it holds nothing; leave it otherwise."""
    try:
        if not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass

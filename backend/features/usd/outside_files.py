"""The files that a publish reads outside its project: they are copied beside it, or they would miss elsewhere."""

from __future__ import annotations

import shutil
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from core.project_setup import is_project_root
from core.publish_store.live_pointer import TMP_PREFIX
from flux_runtime.logs import get_logger

log = get_logger(__name__)

# In the publish folder, beside the versions that read it.
_STORE = "files"


def is_outside(project: Path, file: Path) -> bool:
    """True when *file* does not travel with *project*."""
    # A folder of the project may be a link to another disk: the path as written counts too.
    is_written_inside = file.is_relative_to(project.absolute())
    return not is_written_inside and not file.resolve().is_relative_to(project.resolve())


def find_project(folder: Path) -> Path | None:
    """The project that holds the publish folder *folder*, None out of any project."""
    return next(filter(is_project_root, folder.absolute().parents), None)


def embed_outside_files(project: Path, source: Path, folder: Path, destination: Path) -> list[str]:
    """Write in *destination* the USD *source* with copies, kept in the publish *folder*, of the files outside *project*.

    The files copied; when there is none, nothing is written. Raises UsdFileError when a file cannot be read or copied.
    """
    # Heavy: it loads pxr, which some machines do not have.
    from flux_usd import embed_files  # noqa: PLC0415

    copied = embed_files(source, destination, folder / _STORE, lambda file: is_outside(project, file))
    if copied:
        log.info("%s files outside the project copied in %s: %s", len(copied), folder / _STORE, ", ".join(copied))
    return copied


@contextmanager
def self_contained(source: Path, folder: Path) -> Generator[Path, None, None]:
    """The USD *source* ready for the publish *folder*: itself, or a copy that reads its outside files from there."""
    project = find_project(folder)
    if project is None:
        yield source
        return

    # At the depth of a version folder: the relative paths are already right.
    workspace = folder / f"{TMP_PREFIX}{uuid.uuid4().hex}"
    workspace.mkdir(parents=True)
    try:
        prepared = workspace / source.name
        copied = embed_outside_files(project, source, folder, prepared)
        yield prepared if copied else source
    finally:
        shutil.rmtree(workspace, ignore_errors=True)

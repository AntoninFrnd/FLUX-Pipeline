"""File tools for Windows and slow network shares: safe exists, reads and atomic writes that outlast a short lock, and
deletes that get past read-only bits."""

from __future__ import annotations

import contextlib
import errno
import os
import shutil
import stat
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

TEMP_PREFIX = ".flux_tmp_"
REFUSED_WAITS_S = (0.01, 0.02, 0.05, 0.1, 0.2)

_Result = TypeVar("_Result")


def retry_refused(operation: Callable[[], _Result]) -> _Result:
    """Run *operation*, again for about 0.4 s while Windows refuses the file; the last refusal is raised.

    Another reader, OneDrive or an antivirus holds a file for a moment only: opening it, or replacing it, then
    raises PermissionError.
    """
    for wait in REFUSED_WAITS_S:
        try:
            return operation()
        except PermissionError:
            time.sleep(wait)
    return operation()


def read_shared_text(path: Path | str) -> str:
    """The UTF-8 text of a file other programs use; OSError when it is missing or stays refused."""
    return retry_refused(lambda: Path(path).read_text(encoding="utf-8"))


def replace_text(path: Path | str, text: str, *, newline: str | None = None) -> None:
    """Write *text* in one step (temp file, then rename), so a reader never sees half a file.

    OSError when it cannot be written: the old file is then intact and no temp file is left. *newline* as in ``open``.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=target.parent, prefix=TEMP_PREFIX, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline=newline) as stream:
            stream.write(text)
        retry_refused(lambda: os.replace(temp_name, target))
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp_name)
        raise


def path_exists_safe(path: Path) -> bool:
    """True when *path* exists; False on OS errors too (slow network share, permissions)."""
    try:
        return path.exists()
    except OSError:
        return False


def force_remove(path: Path | str) -> None:
    """Delete a file or a whole folder, clearing the read-only bits."""
    target = Path(path)
    if target.is_dir():
        force_rmtree(target)
        return

    try:
        target.unlink()
    except PermissionError:
        os.chmod(target, stat.S_IWRITE)
        target.unlink()


def force_rmtree(path: Path | str) -> None:
    """Delete the folder *path*, clearing the read-only bits; nothing to do when it does not exist.

    The folder is renamed first: Windows refuses that while another program holds a file inside, so nothing is lost.
    The OSError then carries that file in `filename`, or the folder when no file can be blamed (a program is in it).

    On Windows shutil.rmtree stops with "access denied" at the first read-only entry, common in archived publishes.
    """
    target = Path(path)
    if not target.exists():
        return

    doomed = target.with_name(TEMP_PREFIX + uuid.uuid4().hex[:8])
    try:
        retry_refused(lambda: os.rename(target, doomed))
    except PermissionError as refused:
        held = held_file(target)
        if held is None:
            raise
        raise PermissionError(refused.errno, refused.strerror, str(held)) from refused

    try:
        _rmtree_read_only(doomed)
    except OSError:
        # Whatever is left goes back under its own name, where the user looks for it.
        with contextlib.suppress(OSError):
            os.rename(doomed, target)
        raise


def move_whole(source: Path, target: Path) -> None:
    """Move a file or a folder to *target*, whole or not at all.

    PermissionError, in words for the artist, when a program holds a file of it: shutil.move would then copy, delete
    what it can, and leave half of the folder on each side.
    """
    try:
        retry_refused(lambda: os.rename(source, target))
    except PermissionError as refused:
        held = held_file(source)
        opened = f"{held.relative_to(source).as_posix()} est ouvert" if held else "un fichier est ouvert"
        raise PermissionError(
            f"{source.name} n'a pas bougé : {opened} dans un logiciel. Ferme-le puis recommence."
        ) from refused
    except OSError as other_drive:
        if other_drive.errno != errno.EXDEV:
            raise
        shutil.move(str(source), str(target))


def held_file(folder: Path) -> Path | None:
    """The first file of *folder* another program holds, or None."""
    for path in folder.rglob("*"):
        if not path.is_file():
            continue

        # Renamed to its own name, a file does not change, but Windows checks that nobody holds it.
        try:
            os.rename(path, path)
        except PermissionError:
            return path
    return None


def _rmtree_read_only(folder: Path) -> None:
    # Python 3.12 replaced onerror by onexc; Maya still runs older ones.
    if sys.version_info >= (3, 12):
        shutil.rmtree(folder, onexc=_clear_read_only_and_retry)
    else:
        shutil.rmtree(folder, onerror=_clear_read_only_and_retry)


def _clear_read_only_and_retry(operation: Callable[[str], object], path: str, _error: object) -> None:
    """Make the entry writable, then run again the delete that failed on it."""
    # Someone else deleted the entry meanwhile: that is what the caller wanted.
    with contextlib.suppress(FileNotFoundError):
        os.chmod(path, stat.S_IWRITE)
        operation(path)

"""File tools for Windows and slow network shares: safe exists, and deletes that get past read-only bits."""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
import sys
from collections.abc import Callable
from pathlib import Path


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

    Raises OSError on the first entry that cannot be deleted (held open by another program), with its path in
    `filename`; what was deleted before it is gone.

    On Windows shutil.rmtree stops with "access denied" at the first read-only entry, common in archived publishes.
    """
    target = Path(path)
    if not target.exists():
        return

    # Python 3.12 replaced onerror by onexc; Maya still runs older ones.
    if sys.version_info >= (3, 12):
        shutil.rmtree(target, onexc=_clear_read_only_and_retry)
    else:
        shutil.rmtree(target, onerror=_clear_read_only_and_retry)


def _clear_read_only_and_retry(operation: Callable[[str], object], path: str, _error: object) -> None:
    """Make the entry writable, then run again the delete that failed on it."""
    # Someone else deleted the entry meanwhile: that is what the caller wanted.
    with contextlib.suppress(FileNotFoundError):
        os.chmod(path, stat.S_IWRITE)
        operation(path)

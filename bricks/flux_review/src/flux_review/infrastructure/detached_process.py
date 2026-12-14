"""Start Keyframe so it outlives the caller (backend, CLI)."""

from __future__ import annotations

import subprocess
from pathlib import Path

# Windows only flags; other systems have none and start a plain child.
_DETACHED_FLAGS = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def start_detached(exe: Path, file: str) -> None:
    """Start *exe* on *file*, detached, from its own folder; raises OSError when Windows refuses."""
    subprocess.Popen(
        [str(exe), file],
        cwd=str(exe.parent),
        creationflags=_DETACHED_FLAGS,
        close_fds=True,
    )

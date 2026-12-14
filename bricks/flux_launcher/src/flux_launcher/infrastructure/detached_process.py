"""Start a program as a process of its own, so it outlives the launcher that started it."""

from __future__ import annotations

import os
import subprocess

from flux_launcher.core.command_line import start_command

# DETACHED alone is not enough on Windows (taskkill /T still walks parent links): `start` reparents too.
_DETACHED_PROCESS = 0x00000008
_CREATE_NEW_PROCESS_GROUP = 0x00000200


def start_detached(arguments: list[str], environment: dict[str, str]) -> None:
    """Start *arguments* detached with *environment*; raises OSError or UnsafeArgumentError."""
    if os.name == "nt":
        # shell=True runs cmd's `start`; every argument is quoted and checked by start_command (security S4).
        subprocess.Popen(
            start_command(arguments),
            shell=True,
            close_fds=True,
            env=environment,
            creationflags=_DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP,
        )
        return

    # POSIX: a new session detaches from the launcher's process group.
    subprocess.Popen(arguments, start_new_session=True, close_fds=True, env=environment)

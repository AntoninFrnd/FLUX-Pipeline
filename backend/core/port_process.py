"""The console commands FLUX uses to look at running programs: who listens on a port, what a process is called.

Hub side only (never imported inside a DCC). Pure stdlib, no psutil.
"""

from __future__ import annotations

import os
import re
import subprocess

# Hide the transient console window when shelling out on Windows.
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def run_command(args: list[str]) -> tuple[int, str]:
    """Run a short console command, return (returncode, stdout). The code is -1 when it could not start.

    Decoded as latin-1: netstat, tasklist and taskkill write in the console codepage, which crashes the default
    decoder on a non-English Windows. Every field read here is ASCII, and latin-1 never raises.
    """
    try:
        done = subprocess.run(args, capture_output=True, timeout=8, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return -1, ""
    return done.returncode, (done.stdout or b"").decode("latin-1", "replace")


def listener_pids(port: int) -> list[int]:
    """The processes listening on *port* of this computer."""
    found = _windows_listeners(port) if os.name == "nt" else _posix_listeners(port)
    return list(dict.fromkeys(found))  # no duplicate, same order


def process_name(pid: int) -> str:
    """The program name of *pid* (e.g. 'maya.exe'), empty when unknown."""
    if os.name != "nt":
        return run_command(["ps", "-p", str(pid), "-o", "comm="])[1].strip()
    output = run_command(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])[1]
    match = re.match(r'"([^"]+)"', output.strip())
    return match.group(1) if match else ""


def _windows_listeners(port: int) -> list[int]:
    # Columns: Proto, Local, Foreign, State, PID. States are in English whatever the language of Windows.
    pids: list[int] = []
    for line in run_command(["netstat", "-ano", "-p", "TCP"])[1].splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        local, state, pid = parts[1], parts[3], parts[-1]
        listening = local.endswith(f":{port}") and state.upper().startswith("LISTEN")
        if listening and pid.isdigit():
            pids.append(int(pid))
    return pids


def _posix_listeners(port: int) -> list[int]:
    pids: list[int] = []
    for line in run_command(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"])[1].splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            pids.append(int(parts[1]))
    return pids

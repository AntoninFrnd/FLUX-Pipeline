"""Which process of this PC runs the Discord bots, and the headless bot process (ADR 0076).

One host per PC (per Windows account): a local lock file {pid, mode: app | headless, at}. The process that runs the
bots holds it; a lock whose process is dead is taken over, so two Gateway connections on one token stay avoided.
Headless mode (`--discord-bot`, no HTTP, no window) starts at Windows logon from a shortcut in the user's Startup
folder (no admin, nothing else changed on the PC); while FLUX runs the bots, it waits and takes over when FLUX closes.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flux_runtime.files import retry_refused
from flux_runtime.json_files import JsonEntry
from flux_runtime.logs import get_logger

from flux_notify.core.ports import HeadlessCommand

log = get_logger(__name__)

FLAG = "--discord-bot"
SHORTCUT_NAME = "FLUX bot Discord.lnk"
PID_SLACK_S = 5.0  # small clock steps between process start and lock write
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW
_QUERY_LIMITED = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
_STILL_ACTIVE = 259
_SIGTERM = 15


class ProcessLock:
    """The local lock of the process that runs this PC's bots."""

    def __init__(self, path: Path, mode: str) -> None:
        self.path = path
        self.mode = mode

    def holder(self) -> JsonEntry | None:
        """{pid, mode, at} of the live process holding the lock, None when free."""
        try:
            data: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        record: JsonEntry = data  # pyright: ignore[reportUnknownVariableType]
        try:
            pid = int(record.get("pid") or 0)
            written = float(record.get("at") or 0)
        except (TypeError, ValueError):
            return None
        if not pid_alive(pid):
            return None
        # Windows reuses PIDs: a process born after the lock was written is not its owner. Without this,
        # stop_headless could terminate a stranger (a local render) after a crash or reboot.
        started = pid_started(pid)
        if started is not None and started > written + PID_SLACK_S:
            return None
        return record

    def claim(self) -> bool:
        """Take the lock for this process (or keep it). False when another live process holds it."""
        current = self.holder()
        if current:
            return int(current["pid"]) == os.getpid()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(f".{os.getpid()}.tmp")
            record = {"pid": os.getpid(), "mode": self.mode, "at": time.time()}
            temporary.write_text(json.dumps(record), encoding="utf-8")
            retry_refused(lambda: os.replace(temporary, self.path))
        except OSError as exc:
            log.warning("discord bot lock not written: %s", exc)
            return True  # no lock possible: behave as before the lock existed
        # Two processes may have written at once: the last write wins, the other backs off.
        current = self.holder()
        return not current or int(current["pid"]) == os.getpid()

    def release(self) -> None:
        """Drop the lock when this process holds it."""
        current = self.holder()
        if current and int(current["pid"]) == os.getpid():
            _unlink(self.path)

    def stop_headless(self) -> bool:
        """End the headless process of this PC, if it is the one holding the lock."""
        current = self.holder()
        if not current or current.get("mode") != "headless":
            return False
        try:
            os.kill(int(current["pid"]), _SIGTERM)  # Windows: TerminateProcess
        except OSError as exc:
            log.warning("headless discord bot not stopped: %s", exc)
            return False
        _unlink(self.path)
        return True


class StartupShortcut:
    """The shortcut in the user's Startup folder that starts the headless bot at logon."""

    def __init__(self, folder: Path, command: HeadlessCommand) -> None:
        self.path = folder / SHORTCUT_NAME
        self.command = command

    def enabled(self) -> bool:
        """True when the shortcut exists."""
        return self.path.is_file()

    def install(self) -> Path:
        """Write the shortcut. Paths go through env vars, never in the script. Raises OSError."""
        if os.name != "nt":
            raise OSError("Le bot en arriere-plan n'existe que sous Windows")
        exe, args, cwd = self.command()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        run_powershell(
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:FLUX_LNK); "
            "$s.TargetPath = $env:FLUX_EXE; $s.Arguments = $env:FLUX_ARGS; "
            "$s.WorkingDirectory = $env:FLUX_CWD; $s.WindowStyle = 7; "
            "$s.Description = 'FLUX : bots Discord de ce PC (ADR 0076)'; $s.Save()",
            {"FLUX_LNK": str(self.path), "FLUX_EXE": exe, "FLUX_CWD": cwd, "FLUX_ARGS": subprocess.list2cmdline(args)},
        )
        return self.path

    def remove(self) -> None:
        """Delete the shortcut (nothing when absent)."""
        self.path.unlink(missing_ok=True)

    def spawn(self) -> None:
        """Start the headless process now, outside FLUX's process tree.

        Electron closes the backend with taskkill /T, which would take a direct child with it.
        """
        exe, args, cwd = self.command()
        subprocess.Popen(
            ["cmd", "/c", "start", "", exe, *args],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW if os.name == "nt" else 0,
            close_fds=True,
        )


def startup_folder(environment: Mapping[str, str]) -> Path:
    """The user's Startup folder."""
    appdata = environment.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def run_powershell(script: str, environment: Mapping[str, str]) -> None:
    """Run *script* in a hidden PowerShell with *environment* added. Raises OSError / CalledProcessError."""
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, **environment},
        check=True,
        timeout=30,
        capture_output=True,
        creationflags=NO_WINDOW if os.name == "nt" else 0,
    )


def pid_alive(pid: int) -> bool:
    """True when process *pid* runs (never signals it: os.kill on Windows terminates)."""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == _STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


def pid_started(pid: int) -> float | None:
    """Creation time (epoch) of process *pid*, None when unknown (non Windows, no access)."""
    if os.name != "nt":
        return None
    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not handle:
        return None
    try:
        times = [_FileTime() for _ in range(4)]  # creation, exit, kernel, user
        if not kernel32.GetProcessTimes(handle, *(ctypes.byref(one) for one in times)):
            return None
        ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        return ticks / 1e7 - 11644473600  # 100 ns since 1601 -> Unix
    finally:
        kernel32.CloseHandle(handle)


def _kernel32() -> Any:  # noqa: ANN401 - a ctypes DLL, untyped
    return getattr(ctypes, "windll").kernel32  # noqa: B009 - Windows only, absent from the stubs elsewhere


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        log.debug("discord bot lock not removed: %s", path.name)

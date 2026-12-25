# dcc_identity.py — who is really behind a DCC port.
#
# An instance was identified by its port only. A Houdini closed then reopened takes the
# same port back: FLUX kept targeting "48884" and published from the new scene without a
# word. The identity of an instance is now (port, pid), plus its open scene and version.
#
#   listener_pids()   {port: pid} of every LISTEN socket (one netstat for all ports)
#   process_names()   {pid: exe} (one tasklist)
#   running_pids(dcc) pids of that DCC running (the bridge may not be loaded)
#   details(dcc, port, pid)  {"scene", "version", "state"}: state "connected" or "busy"
#                     (accepts the connection, does not answer in time: an export runs)
#
# Everything is cached a couple of seconds: the status push scans every DCC every 2 s.

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar, cast

_LISTEN_TTL = 1.5
_PROC_TTL = 5.0
# Scene / version of a free instance, and the "busy" answer. A busy bridge is not asked
# more often than a free one: each question waits on its main thread.
_DETAIL_TTL = 8.0
_BUSY_TTL = 8.0

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_lock = threading.Lock()
_cache: dict[str, tuple[float, object]] = {}

_Value = TypeVar("_Value")
Instance = dict[str, Any]
Details = dict[str, Any]

# Exe name pieces of an interactive session per DCC (headless / helper processes excluded:
# FLUX runs hython and mayapy itself, they are not an artist's session).
SESSION_NAMES: dict[str, tuple[str, ...]] = {
    "Maya": ("maya.exe",),
    "Houdini": ("houdini", "hindie", "happrentice", "houdinifx", "houdinicore"),
    "Nuke": ("nuke",),
    "SubstanceP": ("painter",),
    "SubstanceD": ("substance 3d designer", "substance designer"),
    "Mari": ("mari",),
    "Unreal": ("unrealeditor.exe",),
    "ZBrush": ("zbrush",),
    "Blender": ("blender",),
}
# "mcp": assistant servers named after their software (fxhoudinimcp.exe) run without any session open.
_EXCLUDED = ("hython", "hbatch", "hserver", "mayapy", "mayabatch", "husk", "hescape", "unrealeditor-cmd", "mcp")


def _run(args: list[str]) -> str:
    try:
        out = subprocess.run(args, capture_output=True, timeout=6, creationflags=_NO_WINDOW)
        return (out.stdout or b"").decode("latin-1", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def _cached(key: str, ttl: float, fetch: Callable[[], _Value]) -> _Value:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit is not None and now - hit[0] < ttl:
            return cast("_Value", hit[1])
    value = fetch()
    with _lock:
        _cache[key] = (time.monotonic(), value)
    return value


def clear_cache() -> None:
    """Forget every cached answer, for a caller that needs the state of right now."""
    with _lock:
        _cache.clear()


def parse_netstat(text: str) -> dict[int, int]:
    """{port: pid} of the LISTEN lines of ``netstat -ano`` (first pid per port)."""
    pids: dict[int, int] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5 or not parts[3].upper().startswith("LISTEN") or not parts[-1].isdigit():
            continue
        match = re.search(r":(\d+)$", parts[1])
        if match:
            pids.setdefault(int(match.group(1)), int(parts[-1]))
    return pids


def parse_tasklist(text: str) -> dict[int, str]:
    """{pid: exe} of ``tasklist /FO CSV /NH``."""
    names: dict[int, str] = {}
    for line in text.splitlines():
        match = re.match(r'"([^"]+)","(\d+)"', line.strip())
        if match:
            names[int(match.group(2))] = match.group(1)
    return names


def listener_pids() -> dict[int, int]:
    """{port: pid} of every listening socket, empty off Windows."""
    if os.name != "nt":
        return {}
    return _cached("listen", _LISTEN_TTL, _read_listeners)


def process_names() -> dict[int, str]:
    """{pid: exe} of every process, empty off Windows."""
    if os.name != "nt":
        return {}
    return _cached("procs", _PROC_TTL, _read_processes)


def _read_listeners() -> dict[int, int]:
    return parse_netstat(_run(["netstat", "-ano", "-p", "TCP"]))


def _read_processes() -> dict[int, str]:
    return parse_tasklist(_run(["tasklist", "/FO", "CSV", "/NH"]))


def pid_on_port(port: int) -> int | None:
    """Pid listening on *port*, None when nobody or this very process does."""
    pid = listener_pids().get(int(port))
    return pid if pid and pid != os.getpid() else None


def is_session(dcc: str, exe: str) -> bool:
    """True when the executable is an artist's session of *dcc*, not a headless helper."""
    name = exe.lower()
    if any(excluded in name for excluded in _EXCLUDED):
        return False
    return any(piece in name for piece in SESSION_NAMES.get(dcc, ()))


def running_pids(dcc: str, procs: dict[int, str] | None = None) -> list[int]:
    """Pids of interactive sessions of *dcc* (with or without the FLUX bridge)."""
    if dcc not in SESSION_NAMES:
        return []
    procs = process_names() if procs is None else procs
    return sorted(pid for pid, exe in procs.items() if is_session(dcc, exe))


def live_instances(dcc: str, instances: list[Instance], procs: dict[int, str]) -> list[Instance]:
    """Drop ghost instances: the pid on the port is dead, or is not a session of *dcc*.

    Only for DCCs whose session exe is known, and only when the process list was read
    (an empty list = tasklist failed: keep everything rather than hide real instances).
    An instance without pid (netstat failed) is kept.
    """
    if dcc not in ("Maya", "Houdini") or not procs:
        return instances
    live: list[Instance] = []
    for instance in instances:
        if not instance.get("pid") or is_session(dcc, procs.get(instance["pid"], "")):
            live.append(instance)
    return live


def unbridged_pids(dcc: str, instances: list[Instance], procs: dict[int, str]) -> list[int]:
    """Sessions of *dcc* running without a FLUX bridge (no instance holds their pid)."""
    bridged = {instance.get("pid") for instance in instances}
    if None in bridged:  # pid unknown: cannot tell which session it is
        return [] if instances else running_pids(dcc, procs)
    return [pid for pid in running_pids(dcc, procs) if pid not in bridged]


# ── scene / version / busy ─────────────────────────────────────────────────────

_MAYA_INFO = (
    "'\\n'.join([__import__('maya.cmds', fromlist=['cmds']).file(q=True, sceneName=True) or '',"
    " __import__('maya.cmds', fromlist=['cmds']).about(version=True)])"
)


def details(dcc: str, port: int, pid: int | None) -> Details:
    """{"scene", "version", "state"} of the instance (cached per port + pid)."""
    key = f"detail:{dcc}:{port}:{pid}"
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            cached = cast("Details", hit[1])
            ttl = _BUSY_TTL if cached.get("state") == "busy" else _DETAIL_TTL
            if now - hit[0] < ttl:
                return dict(cached)
    try:
        value = _fetch_details(dcc, port)
    except Exception:  # noqa: BLE001 - identity is best effort
        value: Details = {"scene": None, "version": None, "state": "connected"}
    with _lock:
        _cache[key] = (time.monotonic(), value)
    return dict(value)


def _fetch_details(dcc: str, port: int) -> Details:
    """Ask the bridge; a connection that does not answer in time is a busy instance."""
    if dcc == "Maya":
        return _maya_details(port)
    if dcc == "Houdini":
        return _houdini_details(port)
    return {"scene": None, "version": None, "state": "connected"}


def _maya_details(port: int) -> Details:
    from dcc.maya.maya_connection import send_command_direct  # noqa: PLC0415 - only for this software

    answer = send_command_direct(_MAYA_INFO, timeout=0.8, port=port, poll=True)
    if answer is None:
        return {"scene": None, "version": None, "state": "busy"}
    lines: list[str] = []
    for line in answer.replace("\x00", "").splitlines():
        lines.append(line.strip())
    scene = lines[0] if lines else ""
    version = lines[1] if len(lines) > 1 else None
    return {"scene": scene or "", "version": version, "state": "connected"}


def _houdini_details(port: int) -> Details:
    from dcc.houdini.client import HoudiniClient  # noqa: PLC0415 - only for this software

    # the client is not typed yet, hence the casts
    client = HoudiniClient(port=port)
    ping = cast("Details", client._get("/ping", timeout=0.6))  # pyright: ignore
    # answered on Houdini's main thread: slow while it works
    state = cast("Details", client._get("/state", timeout=0.8))  # pyright: ignore
    if "error" in state:
        return {"scene": None, "version": ping.get("version"), "state": "busy"}
    return {"scene": str(state.get("hip_file") or ""), "version": ping.get("version"), "state": "connected"}


def scene_label(scene: str | None) -> str:
    """Short name of a scene path ("sans titre" for an unsaved one)."""
    if scene is None:
        return ""
    name = scene.replace("\\", "/").rsplit("/", 1)[-1]
    return name or "sans titre"

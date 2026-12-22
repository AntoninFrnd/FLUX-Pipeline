# dcc_instances.py — discover running instances of each DCC.
#
# Multi-instance model: a DCC no longer owns a single fixed port but a RANGE
# (constants.DCC_PORT_RANGES). Each running instance holds one open port in that
# range. Discovery = scan the range and report every reachable port as one
# instance. Instance identity is the port itself (unique on localhost), exposed
# as a stable string id "<dcc>:<port>".
# Maya's extra commandPorts for the same PID are aliases, not extra sessions.
#
# An instance is (port, pid). The pid comes from the listening
# socket (core/dcc_identity.py); scene / version / busy are added by the status route.
# The active instance is remembered WITH its pid: when another process takes the port
# back (the chosen Houdini closed, a new one opened), it is not the chosen one anymore
# and nothing is sent to it silently.

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from core.constants import DCC_PORT_RANGES, dcc_port_range
from core.socket_manager import socket_manager

# Short probe: a closed localhost port refuses almost instantly (RST), so a tight
# timeout keeps a full-range scan cheap even across every DCC on each status push.
_SCAN_TIMEOUT_S: float = 0.3

# id, dcc, port, connected, pid, scene, version, state, label
Instance = dict[str, Any]
PortProbe = Callable[[int, float], bool]
# quoted: this line runs at import, and a DCC before Python 3.10 cannot evaluate the union
PidLookup = Callable[[int], "int | None"]


def instance_id(dcc: str, port: int) -> str:
    """Stable identifier for one DCC instance. Port is unique per localhost."""
    return f"{dcc}:{port}"


def make_instance(dcc: str, port: int, connected: bool = True, pid: int | None = None) -> Instance:
    """Build the canonical instance record. scene / version / state are filled by the
    status route (bridge query, cached)."""
    return {
        "id": instance_id(dcc, port),
        "dcc": dcc,
        "port": port,
        "connected": connected,
        "pid": pid,  # process listening on the port
        "scene": None,  # open scene/hip file, when the bridge reports it
        "version": None,  # DCC version string, when the bridge reports it
        "state": "connected",  # or "busy" (accepts, does not answer: export running)
        "label": f"{dcc} :{port}",
    }


def scan_instances(
    dcc: str, *, probe: PortProbe | None = None, timeout: float = _SCAN_TIMEOUT_S, pid_of: PidLookup | None = None
) -> list[Instance]:
    """Probe every port in *dcc*'s range; return one record per instance.

    *probe* defaults to socket_manager.probe_port and is injectable for tests.
    Returns instances ordered by port (ascending). Maya ports belonging to the
    same PID are merged, retaining the selected port or otherwise the lowest.
    """
    if dcc not in DCC_PORT_RANGES:
        return []
    probe_port = probe if probe is not None else socket_manager.probe_port
    ports = list(dcc_port_range(dcc))
    if probe is None:
        ports = _listening_only(ports)
    if pid_of is None:
        pid_of = _default_pid_lookup(dcc, faked_probe=probe is not None)

    instances: list[Instance] = []
    for port in ports:
        if probe_port(port, timeout):
            instances.append(make_instance(dcc, port, pid=pid_of(port)))
    if dcc != "Maya":
        return instances

    if probe is None:
        from core.dcc_identity import live_instances, process_names  # noqa: PLC0415 - tests patch them

        instances = live_instances(dcc, instances, process_names())
    return _merge_maya_ports(instances)


def _listening_only(ports: list[int]) -> list[int]:
    """Keep the ports the LISTEN table shows as open, all of them when the table is unreadable.

    Windows makes a connect to a CLOSED localhost port wait the whole timeout (8 ports = 2.4 s per
    DCC, every status push). Probing still follows: a listener that never accepts (a stuck Maya)
    must fail it.
    """
    from core.dcc_identity import listener_pids  # noqa: PLC0415 - tests patch it

    listening = listener_pids()
    if not listening:
        return ports
    return [port for port in ports if port in listening]


def _default_pid_lookup(dcc: str, *, faked_probe: bool) -> PidLookup:
    from core.dcc_identity import listener_pids, pid_on_port  # noqa: PLC0415 - tests patch them

    # A faked probe (tests) has no real listener: no pid lookup then.
    if faked_probe:

        def no_pid(port: int) -> int | None:
            return None

        return no_pid

    # Keep the raw PID for Maya so a FLUX/backend listener is recognized as
    # foreign, rather than treated as an unknown DCC (pid_on_port hides self).
    if dcc == "Maya":

        def raw_pid(port: int) -> int | None:
            return listener_pids().get(port)

        return raw_pid
    return pid_on_port


def _merge_maya_ports(instances: list[Instance]) -> list[Instance]:
    """One instance per Maya process: startup scripts may open several commandPorts in one.

    The selected port is kept when it belongs to that process, otherwise the lowest.
    """
    selected = _ACTIVE.get("Maya")
    by_pid: dict[int, Instance] = {}
    unknown: list[Instance] = []
    for instance in instances:
        pid = instance["pid"]
        if pid is None:
            unknown.append(instance)  # unknown identity must not merge real sessions
            continue
        is_selected = selected and selected[0] == instance["port"] and selected[1] in (None, pid)
        if pid not in by_pid or is_selected:
            by_pid[pid] = instance
    return sorted([*unknown, *by_pid.values()], key=_port_of)


def _port_of(instance: Instance) -> int:
    return instance["port"]


def scan_all_instances(
    *, probe: PortProbe | None = None, timeout: float = _SCAN_TIMEOUT_S
) -> dict[str, list[Instance]]:
    """Discover instances for every known DCC. Returns {dcc: [instance, ...]}."""
    return {dcc: scan_instances(dcc, probe=probe, timeout=timeout) for dcc in DCC_PORT_RANGES}


# ── Active instance (which one a publish / import talks to) ─────────────────
# Chosen in the launcher menu and pushed here, so backend
# clients with a single entry point (houdini_client) follow the same choice as the
# routes that take an explicit port (Maya). Remembered as (port, pid): a port now held
# by another process is a closed instance (reported in _LOST, never targeted).
# In memory: a restart forgets it, the UI pushes its choice again.
_ACTIVE: dict[str, tuple[int, int | None]] = {}
_LOST: dict[str, Instance] = {}


class InstanceLostError(RuntimeError):
    """The chosen instance was closed and several others run: FLUX will not guess."""


def _current_pid(port: int) -> int | None:
    from core.dcc_identity import pid_on_port  # noqa: PLC0415 - tests patch it

    return pid_on_port(port)


def set_active_port(dcc: str, port: int | None, pid: int | None = None) -> None:
    """Remember the instance of *dcc* the user works with (None clears it). *pid*
    defaults to the process now listening on the port."""
    if dcc not in DCC_PORT_RANGES:
        raise ValueError(f"unknown DCC: {dcc}")
    _LOST.pop(dcc, None)
    if port is None:
        _ACTIVE.pop(dcc, None)
        return
    if int(port) not in dcc_port_range(dcc):
        raise ValueError(f"port {port} outside the {dcc} range")
    _ACTIVE[dcc] = (int(port), pid if pid is not None else _current_pid(int(port)))


def check_active(dcc: str, *, pid_of: PidLookup | None = None) -> int | None:
    """The chosen port when its process is still the chosen one, else None (and the
    loss is kept in lost_active())."""
    entry = _ACTIVE.get(dcc)
    if entry is None:
        return None
    port, pid = entry
    now = (pid_of or _current_pid)(port)
    if pid is not None and now != pid:
        _LOST[dcc] = {"port": port, "pid": pid, "now_pid": now, "at": time.time()}
        _ACTIVE.pop(dcc, None)
        return None
    return port


def get_active_port(dcc: str) -> int | None:
    """Instance port chosen for *dcc* (still the same process), or None."""
    return check_active(dcc)


def active_info(dcc: str) -> dict[str, int | None] | None:
    """{"port", "pid"} of the chosen instance, without checking it still runs."""
    entry = _ACTIVE.get(dcc)
    return {"port": entry[0], "pid": entry[1]} if entry else None


def lost_active(dcc: str) -> Instance | None:
    """{"port", "pid", "now_pid", "at"} when the chosen instance went away."""
    return _LOST.get(dcc)


def resolve_port(dcc: str, *, instances: list[Instance] | None = None, pid_of: PidLookup | None = None) -> int:
    """Port to talk to when the caller gives none (Houdini client).

    The chosen instance when it still runs; else, when the choice was lost, the only
    running instance (it cannot be confused) or InstanceLostError when several run;
    with no choice at all: the lowest running instance, else the base port."""
    port = check_active(dcc, pid_of=pid_of)
    if port is not None:
        return port
    live = instances if instances is not None else scan_instances(dcc)
    if dcc in _LOST and len(live) > 1:
        raise InstanceLostError(
            f"L'instance {dcc} choisie (port {_LOST[dcc]['port']}) a ete fermee et {len(live)} autres tournent : "
            "choisis celle qui travaille dans le launcher de FLUX."
        )
    if live:
        return int(live[0]["port"])
    base, _count = DCC_PORT_RANGES[dcc]
    return base

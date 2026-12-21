"""Farm targeting and throttling for Tractor jobs (pure).

* Blade states from the bridge 'blades' verb: free / busy / nimby / offline.
* Machine targeting (list of PCs, room groups, team groups, exclusions) -> a Tractor service key expression.
  A blade name is a valid service key: validated on a real farm on 2026-10-23 (echo job, -service {<blade>}).
* "X % of the farm" -> a job maxactive (max chunks running at once, 1 slot per blade on that farm).
* No team cap: the engine's Shares (limits.config) share the farm between teams (2026-10-23).
* Rooms: only when the studio environment gives a room_pattern, otherwise no grouping.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta

from flux_runtime.json_files import JsonEntry

from flux_render.core import studio_env

# Blade seen by the engine within this delay = alive (heartbeat every few minutes).
ALIVE_MINUTES = 15
SHARE_BASES = ("alive", "free")
OTHER_GROUP = "autres"
_HOST = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_HEARTBEAT = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})")


def blade_state(blade: JsonEntry, now: datetime | None = None) -> str:
    """free / busy / nimby / offline of one blade row of the bridge."""
    if blade.get("busy"):
        return "busy"
    seen = _heartbeat(blade.get("heartbeattime"))
    now = now or datetime.now()
    if seen is None or now - seen > timedelta(minutes=ALIVE_MINUTES):
        return "offline"
    if blade.get("nimby"):
        return "nimby"
    return "free"


def _heartbeat(value: object) -> datetime | None:
    # Tractor: "2026-10-23 10:55:54.02258+02" (local engine time); the offset is ignored.
    match = _HEARTBEAT.match(str(value or ""))
    if not match:
        return None
    try:
        return datetime.strptime(f"{match.group(1)} {match.group(2)}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def room_of(name: str, pattern: str = "") -> str:
    """Room of a blade from the studio room_pattern. "" = no pattern (no grouping), OTHER_GROUP = no match."""
    if not pattern:
        return ""
    return studio_env.room_of(name, pattern) or OTHER_GROUP


def classify(blades: Iterable[JsonEntry], now: datetime | None = None, room_pattern: str = "") -> list[JsonEntry]:
    """Blades sorted by name with state and room group (room "" when the studio has no room_pattern)."""
    out: list[JsonEntry] = []
    for blade in blades:
        name = str(blade.get("name") or "")
        if not name:
            continue
        busy = blade.get("busy") or None
        out.append({
            "name": name, "state": blade_state(blade, now), "room": room_of(name, room_pattern),
            "slots": int(blade.get("numslots") or 1), "nimby": str(blade.get("nimby") or ""),
            "job": busy.get("jid") if busy else None, "project": busy.get("project") if busy else None,
            "heartbeat": str(blade.get("heartbeattime") or ""),
        })  # fmt: skip
    return sorted(out, key=lambda row: row["name"])


def counts(classified: Iterable[JsonEntry]) -> dict[str, int]:
    """How many blades in each state, plus "alive" (every state but offline)."""
    found = {"free": 0, "busy": 0, "nimby": 0, "offline": 0}
    for blade in classified:
        found[blade["state"]] = found.get(blade["state"], 0) + 1
    found["alive"] = found["free"] + found["busy"] + found["nimby"]
    return found


def rooms(classified: Iterable[JsonEntry]) -> dict[str, list[str]]:
    """{room: [blade names]} of the blades not offline."""
    groups: dict[str, list[str]] = {}
    for blade in classified:
        if blade["state"] != "offline" and blade["room"]:
            groups.setdefault(blade["room"], []).append(blade["name"])
    return dict(sorted(groups.items()))


def check_host(name: str) -> str:
    """*name* when it is a valid machine name. Raises ValueError (French)."""
    if not _HOST.match(name or ""):
        raise ValueError(f"nom de machine invalide : '{name}'")
    return name


def resolve_hosts(
    hosts: Iterable[str],
    groups: Iterable[str],
    team_groups: Mapping[str, list[str]],
    room_groups: Mapping[str, list[str]],
) -> list[str]:
    """Picked PCs plus the PCs of the picked groups (team groups first, then rooms)."""
    out = [check_host(host) for host in hosts]
    for group in groups:
        members = team_groups.get(group)
        if members is None:
            members = room_groups.get(group)
        if members is None:
            raise ValueError(f"groupe de machines inconnu : '{group}'")
        out.extend(check_host(host) for host in members)
    return sorted(set(out))


def service_expression(base: str, include: Iterable[str], exclude: Iterable[str]) -> str:
    """Tractor service key expression: base && (A || B) && !C."""
    included = sorted({check_host(host) for host in include})
    excluded = sorted({check_host(host) for host in exclude} - set(included))
    parts = [f"({base})"] if base and (included or excluded) else ([base] if base else [])
    if included:
        parts.append("(" + " || ".join(included) + ")" if len(included) > 1 else included[0])
    parts += [f"!{host}" for host in excluded]
    return " && ".join(parts)


def cap_from_percent(percent: int, base: str, farm_counts: Mapping[str, int]) -> int:
    """maxactive for 'percent' of the alive (or currently free) blades. 0 = no cap. Never below 1."""
    if not percent:
        return 0
    if base not in SHARE_BASES:
        raise ValueError(f"base de pourcentage inconnue : '{base}' ({', '.join(SHARE_BASES)})")
    return max(1, math.floor(farm_counts.get(base, 0) * percent / 100))

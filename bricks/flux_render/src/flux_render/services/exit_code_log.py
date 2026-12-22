"""Exit codes seen on the team's FLUX render commands (husk), kept in a file beside render.json.

The Advanced tab proposes them for "retry on exit codes" (2026-10-23). Keys are stable (ADR 0004): never rename
them, only add new ones. Every function takes the store file: the host knows where a project keeps it.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import cast

from flux_runtime.json_files import JsonEntry, read_json, write_json

SCHEMA_VERSION = 1
STORE_NAME = "render_exit_codes.json"
# What FLUX knows for sure (seen on a real farm); other codes stay unexplained.
KNOWN: dict[int, str] = {10111: "Tue par Tractor : duree max d'un morceau depassee"}
# A timeout kill is not transient: retrying it would hit the same bound again.
NEVER_PROPOSED = frozenset({10111})
_RENDER_PROGRAMS = ("husk",)
_SEEN_MAX = 5000
_CHECKED_MAX = 500


def read_store(path: Path) -> JsonEntry:
    """{"schema_version", "codes", "seen", "checked"}; a missing or broken file reads as empty."""
    raw = read_json(path)
    out: JsonEntry = {"schema_version": SCHEMA_VERSION, "codes": {}, "seen": [], "checked": {}}
    if isinstance(raw, dict):
        for key in ("codes", "checked"):
            if isinstance(raw.get(key), dict):
                out[key] = raw[key]
        seen = raw.get("seen")
        if isinstance(seen, list):
            out["seen"] = [item for item in cast("list[object]", seen) if isinstance(item, str)]
    return out


def is_render_program(program: str) -> bool:
    """True when *program* is a render command FLUX spools (husk)."""
    name = (program or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name.startswith(_RENDER_PROGRAMS)


def _error_count(job: JsonEntry) -> int:
    try:
        return int(job.get("numError") or 0)
    except (TypeError, ValueError):
        return 0


def jobs_to_check(
    path: Path, project_name: str, jobs: Iterable[JsonEntry], tractor_project: str, limit: int = 20
) -> list[JsonEntry]:
    """FLUX jobs of this team whose error count changed since the last check (newest first)."""
    checked = read_store(path)["checked"]
    todo: list[JsonEntry] = []
    for job in jobs:
        meta: object = job.get("metadata")
        flux_project = cast("JsonEntry", meta).get("flux_project") if isinstance(meta, dict) else None
        projects: object = job.get("projects") or []
        teams = cast("list[object]", projects) if isinstance(projects, list) else [projects]
        if flux_project != project_name or tractor_project not in teams:
            continue
        errors = _error_count(job)
        if errors and checked.get(str(job.get("jid"))) != errors:
            todo.append(job)
    todo.sort(key=lambda job: int(job.get("jid") or 0), reverse=True)
    return todo[:limit]


def record(path: Path, jobs: list[JsonEntry], invocations: Iterable[JsonEntry]) -> int:
    """Count each failed render execution once. Returns how many were new. Raises OSError when not written."""
    store = read_store(path)
    seen = set(store["seen"])
    titles: dict[object, str] = {}
    for job in jobs:
        titles[job.get("jid")] = str(job.get("title") or "")
    new = 0
    for invocation in invocations:
        if not is_render_program(invocation.get("program", "")):
            continue
        key = f"{invocation.get('jid')}:{invocation.get('tid')}:{invocation.get('cid')}:{invocation.get('stoptime')}"
        if key in seen:
            continue
        seen.add(key)
        store["seen"].append(key)
        entry = store["codes"].setdefault(str(int(invocation["rcode"])), {"count": 0})
        entry["count"] = int(entry.get("count") or 0) + 1
        stopped = str(invocation.get("stoptime") or "")
        if stopped >= str(entry.get("last_seen") or ""):
            jid = invocation.get("jid")
            entry.update(last_seen=stopped, last_jid=jid, last_title=titles.get(jid, ""))
        new += 1

    for job in jobs:
        store["checked"][str(job.get("jid"))] = _error_count(job)
    store["seen"] = store["seen"][-_SEEN_MAX:]
    if len(store["checked"]) > _CHECKED_MAX:
        keep = sorted(store["checked"], key=lambda jid: int(jid) if jid.isdigit() else 0)[-_CHECKED_MAX:]
        store["checked"] = {jid: store["checked"][jid] for jid in keep}
    if not write_json(path, store):
        raise OSError("could not write render exit codes")
    return new


def suggestions(path: Path, retry_codes: Iterable[int] | None = None) -> list[JsonEntry]:
    """Codes seen, most frequent first: {code, count, last_seen, last_title, label, active, proposed}."""
    active = set(retry_codes or [])
    out: list[JsonEntry] = []
    for key, entry in read_store(path)["codes"].items():
        try:
            code = int(key)
        except ValueError:
            continue
        out.append({
            "code": code, "count": int(entry.get("count") or 0),
            "last_seen": str(entry.get("last_seen") or ""), "last_title": str(entry.get("last_title") or ""),
            "label": KNOWN.get(code, ""), "active": code in active,
            "proposed": code not in active and code not in NEVER_PROPOSED,
        })  # fmt: skip
    return sorted(out, key=lambda row: (-row["count"], row["code"]))

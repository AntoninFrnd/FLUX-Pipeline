"""roles.json on the shared drive, and the journal of the supervisor entries beside it.

roles.json: {"schema_version": 1, "created_by": "ADAM", "members_only": true, "members": {"ADAM": "supervisor"},
"updated_by": "MILO", "updated_at": "<iso>"}. Writes go through flux_runtime (temp file then rename, a lock across
workstations).
"""

from __future__ import annotations

import json
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flux_runtime.json_files import append_lock, read_json, write_json

from flux_roles.core.ports import JournalLine, Roles
from flux_roles.core.ranks import SCHEMA_VERSION

ACCESS_JOURNAL_NAME = "sup_access.jsonl"


def read_roles_file(path: Path) -> dict[str, Any] | None:
    """The stored document, or None when the file does not exist or holds no JSON object."""
    if not path.is_file():
        return None
    stored = read_json(path)
    return stored if isinstance(stored, dict) else None


def write_roles_file(path: Path, roles: Roles, actor: str | None) -> None:
    """Replace roles.json with *roles*, signed by *actor*; raises OSError when the write failed."""
    document = {
        "schema_version": SCHEMA_VERSION,
        "created_by": roles["created_by"],
        "members_only": roles["members_only"],
        "members": dict(sorted(roles["members"].items())),
        "updated_by": actor,
        "updated_at": now_iso(),
    }
    if not write_json(path, document):
        raise OSError(f"Ecriture de {path.name} impossible")


def roles_file_lock(path: Path) -> AbstractContextManager[None]:
    """One role change at a time on *path*, across threads and workstations."""
    return append_lock(path)


def append_journal_line(path: Path, line: JournalLine) -> None:
    """Append one JSON line to the supervisor entry journal; raises OSError when the share refused it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(line, ensure_ascii=False) + "\n")


def now_iso() -> str:
    """The current UTC time, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")

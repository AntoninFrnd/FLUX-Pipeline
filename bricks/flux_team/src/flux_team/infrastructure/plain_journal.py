"""The team journal without the FLUX backend: same files, `<folder>/<AUTHOR>.jsonl`, one operation per line.

Every writer appends to its own file, nobody rewrites a shared one. Reading merges every journal ordered by (at,
author, seq): a put merges its fields into the record, a del removes it. The FLUX backend plugs in the TOOL pages'
journal instead, which also checks field types, keeps an etag and compacts big journals; this one does none of that.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from flux_team.core.errors import TeamError
from flux_team.core.ports import Operation, Record

JOURNAL_SUFFIX = ".jsonl"
_AUTHOR = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_RID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class PlainJournal:
    """Per author JSONL journals read and appended as they are."""

    def read(self, folder: Path, known_etag: str | None = None) -> dict[str, Any]:
        """{etag: None, unchanged: False, records}: without an etag, every read parses the journals."""
        return {"etag": None, "unchanged": False, "records": _merge(_read_operations(folder))}

    def write(self, folder: Path, operations: list[Operation], user: str) -> dict[str, Any]:
        """Append *operations* to *user*'s journal: {rids, etag: None}. A put without rid gets a new one."""
        if not _AUTHOR.match(user or ""):
            raise TeamError("utilisateur inconnu : un nom de lettres, chiffres, . _ ou -", 403)

        first_seq = time.time_ns()
        lines: list[dict[str, Any]] = []
        for index, operation in enumerate(operations):
            lines.append(_journal_line(operation, user, first_seq + index))

        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / f"{user}{JOURNAL_SUFFIX}", "a", encoding="utf-8", newline="\n") as stream:
            for line in lines:
                stream.write(json.dumps(line, ensure_ascii=False) + "\n")
        return {"rids": [line["rid"] for line in lines], "etag": None}


def _journal_line(operation: Operation, user: str, seq: int) -> dict[str, Any]:
    kind = operation.get("op")
    if kind not in ("put", "del"):
        raise TeamError("op : put ou del")

    rid = operation.get("rid")
    if rid is None and kind == "del":
        raise TeamError("del sans rid")
    if rid is None:
        rid = f"{re.sub(r'[^A-Za-z0-9]', '', user)[:12] or 'x'}_{time.time_ns() // 1_000_000:x}_{secrets.token_hex(3)}"
    elif not _RID.match(str(rid)):
        raise TeamError("rid invalide")

    line: dict[str, Any] = {"op": kind, "rid": rid, "at": datetime.now().isoformat(timespec="milliseconds"), "seq": seq}
    if kind == "put":
        line["fields"] = operation.get("fields") or {}
    return line


def _read_operations(folder: Path) -> list[dict[str, Any]]:
    if not folder.is_dir():
        return []

    operations: list[dict[str, Any]] = []
    for path in sorted(folder.glob(f"*{JOURNAL_SUFFIX}")):
        if _AUTHOR.match(path.stem):
            operations.extend(_read_journal(path))

    operations.sort(
        key=lambda operation: (str(operation.get("at", "")), operation["user"], int(operation.get("seq") or 0))
    )
    return operations


def _read_journal(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []

    operations: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        try:
            parsed: object = json.loads(raw_line)
        except ValueError:
            # A line cut by a crash or a sync in progress is skipped.
            continue
        if not isinstance(parsed, dict):
            continue
        operation = cast("dict[str, Any]", parsed)
        if operation.get("op") in ("put", "del") and _RID.match(str(operation.get("rid", ""))):
            # The file names the author, not the line.
            operation["user"] = path.stem
            operations.append(operation)
    return operations


def _merge(operations: list[dict[str, Any]]) -> list[Record]:
    records: dict[str, Record] = {}
    for operation in operations:
        rid = operation["rid"]
        if operation["op"] == "del":
            records.pop(rid, None)
            continue

        record = records.get(rid)
        if record is None:
            record = {"rid": rid, "_created_by": operation["user"], "_created_at": operation.get("at")}
            records[rid] = record
        fields: dict[str, Any] = operation.get("fields") or {}
        for key, value in fields.items():
            if not key.startswith("_") and key != "rid":
                record[key] = value
        record["_by"] = operation["user"]
        record["_at"] = operation.get("at")

    return sorted(records.values(), key=lambda record: (str(record.get("_created_at") or ""), record["rid"]))

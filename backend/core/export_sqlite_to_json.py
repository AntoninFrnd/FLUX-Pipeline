# export_sqlite_to_json.py — one-shot SQLite -> JSON metadata export.
#
# Reverse of migrate_json_to_sqlite. A workspace shared by a team on OneDrive must
# run on the JSON backend (SQLite is refused there by the factory). Writes made
# while SQLite was active live only in the base; this puts them back on disk.
#
# Guarantees:
#   * DRY RUN by default - nothing is written without --apply.
#   * NO SILENT LOSS - an existing file that differs is backed up next to itself
#     (<name>.bak-sqlite-<stamp>) before it is replaced.
#   * LOGS ARE MERGED, not replaced - entries written on disk by teammates while
#     the base was active are kept; base entries are added by "id".
#   * STALE KEYS SKIPPED - a doc whose folder no longer exists (test temp dirs,
#     moved projects), or outside the exported workspace, is never written.
#   * config.json is never exported: it is this machine's bootstrap file. Only its
#     metadata_backend is switched to "json" (with --apply).

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from flux_runtime.json_files import JsonDocument, JsonEntry, invalidate_cache, read_jsonl, write_json, write_jsonl
from flux_runtime.logs import get_logger

from core.constants import SETUP_DIR
from core.doc_keys import to_store
from core.migrate_json_to_sqlite import json_locator

log = get_logger(__name__)

_LOG_COLLECTIONS = ("activity_log", "chat_log", "mentions_log")

# (collection, doc_id) -> the raw JSON text, or the entries of a log.
_Documents = list[tuple[str, str, str]]
_Logs = dict[tuple[str, str], list[JsonEntry]]


@dataclass
class ExportReport:
    """What the export wrote, left alone or skipped. Paths as strings."""

    written: list[str] = field(default_factory=list[str])
    unchanged: list[str] = field(default_factory=list[str])
    backed_up: list[str] = field(default_factory=list[str])
    skipped_stale: list[str] = field(default_factory=list[str])
    skipped_foreign: list[str] = field(default_factory=list[str])
    merged_entries: int = 0

    def __str__(self) -> str:
        lines = [
            "SQLite -> JSON export report:",
            f"  written   {len(self.written)}",
            f"  unchanged {len(self.unchanged)}",
            f"  backed up {len(self.backed_up)}",
            f"  stale     {len(self.skipped_stale)} (folder missing, not recreated)",
            f"  foreign   {len(self.skipped_foreign)} (outside the workspace)",
            f"  log entries added from the base: {self.merged_entries}",
        ]
        lines += [f"    write  {p}" for p in self.written]
        lines += [f"    backup {p}" for p in self.backed_up]
        return "\n".join(lines)


def _read_disk_json(path: Path) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _backup(path: Path, stamp: str) -> Path:
    copy = path.with_name(f"{path.name}.bak-sqlite-{stamp}")
    shutil.copy2(path, copy)
    return copy


def _merge_log(disk: list[JsonEntry], base: list[JsonEntry]) -> tuple[list[JsonEntry], int]:
    """Union by "id" (disk version wins on a shared id). Entries without an id are
    deduplicated on their canonical JSON. Sorted by id when every entry has one:
    ids start with a UTC-like timestamp, so this is chronological."""

    seen = {_entry_key(entry) for entry in disk}
    merged = list(disk)
    added = 0
    for entry in base:
        key = _entry_key(entry)
        if key not in seen:
            seen.add(key)
            merged.append(entry)
            added += 1
    if merged and all(entry.get("id") for entry in merged):
        merged.sort(key=_id_of)
    return merged, added


def _entry_key(entry: JsonEntry) -> str:
    entry_id = entry.get("id")
    return f"id:{entry_id}" if entry_id else "raw:" + json.dumps(entry, sort_keys=True)


def _id_of(entry: JsonEntry) -> str:
    return str(entry["id"])


def _in_scope(target: Path, workspace_root: Path | None, report: ExportReport) -> bool:
    if workspace_root is not None:
        try:
            target.resolve().relative_to(Path(workspace_root).resolve())
        except ValueError:
            report.skipped_foreign.append(str(target))
            return False
    # A project's setup folder is created on write: the project folder itself must exist.
    home = target.parent.parent if target.parent.name == SETUP_DIR else target.parent
    if not home.is_dir():
        report.skipped_stale.append(str(target))
        return False
    return True


def export_to_json(
    db_path: Path,
    *,
    projects_dir: Path,
    users_dir: Path,
    prefs_path: Path,
    apply: bool = False,
    include_modif_log: bool = True,
    workspace_root: Path | None = None,
) -> ExportReport:
    """Export every document/log of the base at *db_path* back to JSON files.

    With *workspace_root*, targets outside it (another workspace) are skipped.
    """
    json_locate = json_locator(Path(projects_dir), Path(users_dir), Path(prefs_path))

    # Logical keys back to this machine's store keys; legacy path keys pass through.
    def locate(collection: str, doc_id: str) -> Path:
        store_key = to_store(collection, doc_id, flux_root=Path(projects_dir).parent, projects_dir=Path(projects_dir))
        return json_locate(collection, store_key)

    report = ExportReport()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    documents, logs = _read_base(Path(db_path))

    for collection, doc_id, raw in documents:
        if collection == "config":
            continue  # bootstrap file of this machine, see module header
        if collection == "modif_log" and not include_modif_log:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        target = locate(collection, doc_id)
        if _in_scope(target, workspace_root, report):
            _export_document(target, data, report, stamp, apply=apply)

    for (collection, doc_id), entries in logs.items():
        if collection not in _LOG_COLLECTIONS:
            continue
        target = locate(collection, doc_id)
        if _in_scope(target, workspace_root, report):
            _export_log(target, entries, report, stamp, apply=apply)

    return report


def _read_base(db_path: Path) -> tuple[_Documents, _Logs]:
    # Read-only: never create, migrate or checkpoint the base we export from.
    logs: _Logs = {}
    with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)) as conn:
        documents = conn.execute("SELECT collection, doc_id, data FROM documents").fetchall()
        rows = conn.execute("SELECT collection, doc_id, entry FROM logs ORDER BY collection, doc_id, seq")
        for collection, doc_id, raw in rows:
            try:
                entry = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict):
                logs.setdefault((collection, doc_id), []).append(cast("JsonEntry", entry))
    return documents, logs


def _export_document(target: Path, data: JsonDocument, report: ExportReport, stamp: str, *, apply: bool) -> None:
    if target.exists():
        if _read_disk_json(target) == data:
            report.unchanged.append(str(target))
            return
        if apply:
            report.backed_up.append(str(_backup(target, stamp)))
    if apply and not write_json(target, data):
        log.error("Export failed for %s", target)
        return
    report.written.append(str(target))


def _export_log(target: Path, entries: list[JsonEntry], report: ExportReport, stamp: str, *, apply: bool) -> None:
    invalidate_cache(target)
    disk = read_jsonl(target) if target.exists() else []
    merged, added = _merge_log(disk, entries)
    if added == 0:
        report.unchanged.append(str(target))
        return
    report.merged_entries += added
    if apply:
        if target.exists():
            report.backed_up.append(str(_backup(target, stamp)))
        if not write_jsonl(target, merged):
            log.error("Export failed for %s", target)
            return
    report.written.append(str(target))


def _switch_config_to_json(config_path: Path) -> None:
    data = _read_disk_json(config_path)
    if not isinstance(data, dict):
        return
    data = cast("dict[str, Any]", data)
    data["metadata_backend"] = "json"
    config_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """CLI entry.

    Usage: python -m core.export_sqlite_to_json [db_path] [--apply] [--no-modif-log]
    Dry run without --apply. db_path defaults to the configured base.
    """
    from core import paths  # noqa: PLC0415 - looked up at the call, tests patch it
    from core.repository_factory import _sqlite_db_path  # noqa: PLC0415  # pyright: ignore[reportPrivateUsage]

    args = list(sys.argv[1:] if argv is None else argv)
    apply = "--apply" in args
    include_modif_log = "--no-modif-log" not in args
    args = [a for a in args if not a.startswith("--")]

    try:
        db_path = Path(args[0]) if args else _sqlite_db_path()
        projects_dir = paths.get_projects_dir()
        users_dir = paths.get_users_dir()
        prefs_path = paths.get_prefs_path()
    except RuntimeError as exc:
        sys.stdout.write(f"Cannot export: {exc}\n")
        return 1
    if not db_path.exists():
        sys.stdout.write(f"No base at {db_path}\n")
        return 1

    sys.stdout.write(f"{'EXPORT' if apply else 'DRY RUN'} SQLite -> JSON from {db_path}\n")
    report = export_to_json(
        db_path,
        projects_dir=projects_dir,
        users_dir=users_dir,
        prefs_path=prefs_path,
        apply=apply,
        include_modif_log=include_modif_log,
        workspace_root=paths.get_flux_root(),
    )
    sys.stdout.write(f"{report}\n")
    if apply:
        _switch_config_to_json(paths.get_config_json_path())
        sys.stdout.write("config.json: metadata_backend=json. The base is left untouched.\n")
    else:
        sys.stdout.write("Nothing written. Re-run with --apply.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# file_browser.py — read-only file browsing within a project path.

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.paths import is_subpath
from core.publish_store.modif_log import get_logs_for_file, read_logs
from flux_naming.naming import get_base_name
from core.logger import get_logger

log = get_logger(__name__)

def list_folders(project_path: Path, parent_rel: str = "") -> list[str]:
    """Return immediate subdirectory names under project_path/parent_rel.

    Excludes hidden directories (starting with '.').
    """
    project_path = project_path.resolve()
    target = (project_path / parent_rel).resolve() if parent_rel else project_path

    if not is_subpath(target, project_path) and target != project_path:
        log.warning("list_folders: %s is outside project root", target)
        return []

    try:
        return sorted(
            d.name for d in target.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        )
    except OSError as e:
        log.warning("list_folders error at %s: %s", target, e)
        return []


def list_files_immediate(folder_path: Path) -> list[Path]:
    """Return immediate (non-recursive) files in *folder_path*, excluding .json files."""
    folder_path = folder_path.resolve()
    try:
        return sorted(
            [p for p in folder_path.iterdir() if p.is_file() and p.suffix.lower() != ".json"],
            key=lambda p: p.name.lower(),
        )
    except OSError as e:
        log.warning("list_files_immediate error at %s: %s", folder_path, e)
        return []


def get_file_info(file_path: Path, project_path: Path, logs_cache: dict[Path, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """Return the most recent modif_log entry for *file_path*, or empty dict.

    *logs_cache* (folder -> parsed modif_logs) lets a folder listing parse each log once.
    """
    empty = {"name": file_path.name, "base_name": "", "version": "", "date": "", "time": "", "modification": "", "user": ""}
    file_path = file_path.resolve()
    project_path = project_path.resolve()

    if not is_subpath(file_path, project_path):
        log.warning("get_file_info: %s is outside project root", file_path)
        return empty

    folder = file_path.parent
    base = get_base_name(file_path.name)

    def logs_for(where: Path) -> list[dict]:
        if logs_cache is None:
            return get_logs_for_file(where, base)
        if where not in logs_cache:
            logs_cache[where] = read_logs(where)
        return [e for e in logs_cache[where] if e.get("name", "").startswith(base)]

    entries = logs_for(folder)

    # Per-format layout: the file sits in <instance>/<ext>/, but the modif log is
    # written once at the instance leaf (<instance>/modif_logs.json). Fall back one
    # level up so the info panel still finds the history for a format-nested file.
    if not entries:
        entries = logs_for(folder.parent)

    if not entries:
        empty["base_name"] = base
        return empty

    entry = entries[0]
    return {
        "name":         file_path.name,
        "base_name":    base,
        "version":      entry.get("version", ""),
        "date":         entry.get("date", ""),
        "time":         entry.get("time", ""),
        "modification": entry.get("modification", ""),
        "user":         entry.get("user", ""),
    }


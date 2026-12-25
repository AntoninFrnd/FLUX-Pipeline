"""What the file browser shows of one file: its base name and the newest entry of its modif log."""

from __future__ import annotations

from pathlib import Path

from flux_naming.constants import LIVE_LABEL
from flux_naming.naming import get_base_name
from flux_runtime.logs import get_logger

from flux_importer.core.ports import LogsCache, ModifLogEntry, ReadModifLogs
from flux_importer.infrastructure.project_files import is_inside

log = get_logger(__name__)

INFO_KEYS = ("version", "date", "time", "modification", "user")
_USD_SUFFIXES = (".usd", ".usda", ".usdc")


class FileBrowser:
    """File info over the pipe's modif logs."""

    def __init__(self, read_logs: ReadModifLogs) -> None:
        self._read_logs = read_logs

    def file_info(self, file_path: Path, project_path: Path, logs_cache: LogsCache | None = None) -> dict[str, object]:
        """The newest modif-log entry of *file_path*, empty values when it has none or lies outside the project.

        *logs_cache* (folder -> its modif logs) lets a folder listing read each log once.
        """
        info: dict[str, object] = {"name": file_path.name, "base_name": ""}
        for key in INFO_KEYS:
            info[key] = ""
        file_path = file_path.resolve()
        project_path = project_path.resolve()

        if not is_inside(file_path, project_path):
            log.warning("get_file_info: %s is outside project root", file_path)
            return info

        base = get_base_name(file_path.name)
        info["base_name"] = base

        # Per-format layout: the file sits in <instance>/<ext>/, but the modif log is written once at the instance
        # leaf, so one level up still finds the history of a format-nested file.
        entries = self._entries_of(file_path.parent, base, logs_cache)
        if not entries:
            entries = self._entries_of(file_path.parent.parent, base, logs_cache)
        if not entries:
            return info

        newest = entries[0]
        for key in INFO_KEYS:
            info[key] = newest.get(key, "")
        info["outside"] = _outside_edits(file_path.name, entries)
        return info

    def _entries_of(self, folder: Path, base: str, logs_cache: LogsCache | None) -> list[ModifLogEntry]:
        if logs_cache is None:
            entries = self._read_logs(folder)
        else:
            if folder not in logs_cache:
                logs_cache[folder] = self._read_logs(folder)
            entries = logs_cache[folder]
        matching: list[ModifLogEntry] = []
        for entry in entries:
            if str(entry.get("name", "")).startswith(base):
                matching.append(entry)
        return matching


def _outside_edits(file_name: str, entries: list[ModifLogEntry]) -> object:
    """What a USD file touches outside its department: the note of its version, the newest one for a live file."""
    path = Path(file_name)
    if path.suffix not in _USD_SUFFIXES:
        return []
    version = path.stem.rpartition("_")[2]
    if version == LIVE_LABEL:
        return entries[0].get("outside", [])
    for entry in entries:
        if entry.get("version") == version:
            return entry.get("outside", [])
    return []

"""The storage side shared by the polled feeds: append with rotation, monthly archives, read state.

Read state: a log is append-only, so a per-entry "read" flag cannot be flipped without rewriting it. Each
log has a small companion document {"read_ids": [...]}; marking read rewrites only that document, pruned to
the ids still in the hot log so it stays bounded. Two artists marking at the same instant may drop one
add: harmless, the entry can be marked again.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import cast

from flux_runtime.logs import get_logger

from flux_activity.core.history import HistoryLimits, by_month, needs_rotation, split_hot_cold
from flux_activity.core.ports import FeedFiles, FeedStore
from flux_activity.core.records import Entry, chronological_key, read_state_file

READ_STATE = "read_state"
ARCHIVES = "feed_archive"

log = get_logger(__name__)


class Feeds:
    """The polled feeds of one pipe, over its store and its files."""

    def __init__(self, store: FeedStore, files: FeedFiles, limits: HistoryLimits | None = None) -> None:
        self._store = store
        self._files = files
        self._limits = limits or HistoryLimits()

    def append(self, collection: str, log_file: Path, entries: list[Entry], archive_stem: str) -> bool:
        """Append *entries* to a hot log in one atomic write, then rotate it when it grew too big.

        Returns the append result: a failed rotation is logged and retried at the next append.
        """
        doc_id = str(log_file)
        if not self._store.append_log(collection, doc_id, entries):
            return False

        try:
            # The rotation reads then rewrites the log: hold it so no racing append is lost.
            with self._store.log_transaction(collection, doc_id):
                self._rotate(collection, doc_id, archive_stem)
        except Exception as exc:  # noqa: BLE001  any store failure here must not fail the append
            log.warning("History rotation for %s skipped: %s", archive_stem, exc)

        return True

    def read_archive(self, archive_stem: str, limit: int = 200, offset: int = 0) -> tuple[list[Entry], bool]:
        """(entries newest first, has_more) from the monthly archives, reading only the months needed."""
        try:
            folder = self._files.archive_dir()
        except RuntimeError:
            return [], False
        if not folder.exists():
            return [], False

        newest_month_first = sorted(folder.glob(f"{archive_stem}_*.json"), reverse=True)
        collected: list[Entry] = []
        for archive in newest_month_first:
            collected.extend(sorted(self._archive_entries(archive), key=chronological_key, reverse=True))
            # One entry past the page tells whether there is more.
            if len(collected) > offset + limit:
                break

        return collected[offset : offset + limit], len(collected) > offset + limit

    def read_ids(self, log_file: Path) -> set[str]:
        """The ids marked read in *log_file*."""
        document = self._store.get(READ_STATE, str(read_state_file(log_file)))
        if not isinstance(document, dict):
            return set()

        ids = cast("dict[str, object]", document).get("read_ids", [])
        if not isinstance(ids, list):
            return set()
        return {str(read_id) for read_id in cast("list[object]", ids)}

    def mark_read(self, log_file: Path, ids: set[str], live_ids: set[str]) -> bool:
        """Add *ids* to the read ids of *log_file*, keeping only the ids still in the log."""
        current = self.read_ids(log_file)
        updated = (current | ids) & live_ids
        if updated == current:
            return True
        return self._store.set(READ_STATE, str(read_state_file(log_file)), {"read_ids": sorted(updated)})

    def _rotate(self, collection: str, doc_id: str, archive_stem: str) -> None:
        entries = self._store.read_log(collection, doc_id, fresh=True)
        if not needs_rotation(len(entries), self._limits):
            return

        hot, cold = split_hot_cold(entries, self._limits, datetime.now())
        if cold:
            self._archive(archive_stem, cold)
        self._store.replace_log(collection, doc_id, hot)

    def _archive(self, archive_stem: str, cold: list[Entry]) -> None:
        """Add *cold* entries to the archive of their month."""
        self._files.archive_dir().mkdir(parents=True, exist_ok=True)

        for month, batch in by_month(cold).items():
            archive = self._files.archive_file(archive_stem, month)
            merged = self._archive_entries(archive) + batch
            if not self._store.set(ARCHIVES, str(archive), merged):
                log.error("Failed to write archive %s (%d events may be unarchived)", archive, len(batch))

    def _archive_entries(self, archive: Path) -> list[Entry]:
        document = self._store.get(ARCHIVES, str(archive))
        if not isinstance(document, list):
            return []
        return list(cast("list[Entry]", document))

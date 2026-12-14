"""FeedStore on plain files, for the brick without the FLUX backend: each doc_id is the file path.

JSONL logs appended under the cross-machine lock of flux_runtime, small documents written atomically. No
read cache: the command line reads once. The collection name only matters to a database store.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from flux_runtime.json_files import append_jsonl, append_lock, read_json, read_jsonl, write_json, write_jsonl

from flux_activity.core.ports import StatSignature
from flux_activity.core.records import Entry


class FileStore:
    """Logs and documents as files at their own path."""

    def read_log(
        self, collection: str, doc_id: str, *, fresh: bool = False, sig: StatSignature | None = None
    ) -> list[Entry]:
        """The entries of the log file, oldest first ([] when missing)."""
        return read_jsonl(doc_id)

    def append_log(self, collection: str, doc_id: str, entries: list[Entry]) -> bool:
        """Append *entries* in one write, under the append lock."""
        return append_jsonl(doc_id, entries)

    def replace_log(self, collection: str, doc_id: str, entries: list[Entry]) -> bool:
        """Rewrite the log file atomically."""
        return write_jsonl(doc_id, entries)

    def log_transaction(self, collection: str, doc_id: str) -> AbstractContextManager[None]:
        """The append lock of the log file."""
        return append_lock(doc_id)

    def get(self, collection: str, doc_id: str) -> object:
        """The JSON document, or None when the file does not exist."""
        if not Path(doc_id).is_file():
            return None
        return read_json(doc_id)

    def set(self, collection: str, doc_id: str, data: dict[str, Any] | list[Any]) -> bool:
        """Write the JSON document atomically."""
        return write_json(doc_id, data)

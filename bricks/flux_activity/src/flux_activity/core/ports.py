"""What activity asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in its metadata repository (it already has the store methods), its paths and the
account aliases; the brick's own command line plugs in plain files under one folder and plain names.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Protocol

from flux_activity.core.records import Entry

# (mtime_ns, size) of a log file, when the caller already took it for an ETag.
StatSignature = tuple[int, int]

# Hands one event (kind, payload) to whoever listens; never raises. Kinds below.
Emit = Callable[[str, dict[str, Any]], None]
PUBLISH_DONE = "publish_done"  # user, filename, project, dest_folder, soft
MENTIONS = "mentions"  # from_user, targets, project, kind, detail, entity, text


class FeedStore(Protocol):
    """Where logs (append-only entry lists) and small documents live, each addressed by its file path."""

    def read_log(
        self, collection: str, doc_id: str, *, fresh: bool = False, sig: StatSignature | None = None
    ) -> list[Entry]:
        """The entries of a log, oldest first; *fresh* skips any cache."""
        ...

    def append_log(self, collection: str, doc_id: str, entries: list[Entry]) -> bool:
        """Append *entries* in one atomic write."""
        ...

    def replace_log(self, collection: str, doc_id: str, entries: list[Entry]) -> bool:
        """Rewrite a whole log (rotation only)."""
        ...

    def log_transaction(self, collection: str, doc_id: str) -> AbstractContextManager[None]:
        """Hold a log so a read then a rewrite never loses a racing append."""
        ...

    def get(self, collection: str, doc_id: str) -> object:
        """A small document, or None."""
        ...

    def set(self, collection: str, doc_id: str, data: dict[str, Any] | list[Any]) -> bool:
        """Replace a small document."""
        ...


class FeedFiles(Protocol):
    """Where the feeds of the pipe are. A method raises RuntimeError while the pipe has no root yet."""

    def flux_root(self) -> Path | None:
        """The shared root that portable paths are written against."""
        ...

    def activity_log(self) -> Path:
        """The project journal (publishes and events)."""
        ...

    def mentions_log(self) -> Path:
        """The @mentions of every artist."""
        ...

    def project_chat(self, project: str) -> Path:
        """The team chat of *project* (its folder must exist for the chat to be used)."""
        ...

    def archive_dir(self) -> Path:
        """The folder of the monthly archives rotated out of the logs."""
        ...

    def archive_file(self, stem: str, month: str) -> Path:
        """The archive of feed *stem* for *month* ("YYYYMM")."""
        ...


class Names(Protocol):
    """Artist names as the pipe knows them: an artist may have been renamed since an entry was written."""

    def current(self, name: str) -> str:
        """The current name of *name*."""
        ...

    def same(self, first: object, second: object) -> bool:
        """True when both are the same artist (case-insensitive, renames followed)."""
        ...

    def renamed(self) -> Mapping[str, str]:
        """{old name: current name} of every renamed artist."""
        ...


class PlainNames:
    """Names of a pipe without renames: case-insensitive comparison only."""

    def current(self, name: str) -> str:
        """*name* itself."""
        return name

    def same(self, first: object, second: object) -> bool:
        """True when both are non-empty and equal, case ignored."""
        if not first or not second:
            return False
        return str(first).strip().upper() == str(second).strip().upper()

    def renamed(self) -> Mapping[str, str]:
        """Nobody was renamed."""
        return {}


def with_current_names(entry: Entry, keys: tuple[str, ...], names: Names) -> Entry:
    """A copy of *entry* where each name under *keys* is the artist's current name (other values kept)."""
    shown = dict(entry)

    for key in keys:
        value = shown.get(key)
        if isinstance(value, str) and value:
            shown[key] = names.current(value)

    return shown

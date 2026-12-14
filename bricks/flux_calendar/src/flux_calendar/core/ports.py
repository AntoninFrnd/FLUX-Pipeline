"""What the team calendar asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in its metadata repository (JSON, SQLite or remote), the activity journal with its monthly
archives, and the account aliases (an artist may have been renamed since an item was written). The brick's own
command line plugs in one calendar.json file and plain names; it has no journal.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

# One calendar.json: {"version", "items": [item, ...]}; an item and a journal event are plain JSON objects.
Document = dict[str, Any]
Item = dict[str, Any]
Event = dict[str, Any]

# True when both names are the same artist. Both are already stripped.
SameUser = Callable[[str, str], bool]


class CalendarStore(Protocol):
    """Where calendar.json lives: one document per project in the "calendar" collection."""

    def get(self, collection: str, doc_id: str) -> object:
        """The stored document, or None."""
        ...

    def set(self, collection: str, doc_id: str, data: dict[str, Any] | list[Any]) -> bool:
        """Replace the document atomically; False when the write failed."""
        ...


class PublishJournal(Protocol):
    """The activity journal of the pipe: a hot log, rotated into monthly archives."""

    def recent(self, project: str) -> list[Event]:
        """The publish events of *project* still in the hot log; raises RuntimeError while the pipe has no root."""
        ...

    def archived(self, month: str) -> list[Event]:
        """Every event of the archive of *month* ("YYYYMM"); empty when there is none or it is unreadable."""
        ...


def plain_same_user(first: str, second: str) -> bool:
    """Names of a pipe without renames: equal when non-empty, case ignored."""
    return bool(first) and first.upper() == second.upper()

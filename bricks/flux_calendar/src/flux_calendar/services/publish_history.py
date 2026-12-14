"""Publishes of a project between two dates, read from the pipe's journal and its monthly archives."""

from __future__ import annotations

from flux_calendar.core.ports import Event, PublishJournal
from flux_calendar.core.publishes import day_range, months_between, select_publishes


def publishes_between(journal: PublishJournal, project: str, start: str, end: str) -> list[Event]:
    """Publishes of *project* from *start* to *end* (YYYY-MM-DD, inclusive), oldest first.

    Each one is {id, date, time, user, file, dest_folder}. Raises ValueError on bad dates or a range too long;
    returns nothing while the pipe has no root yet.
    """
    start, end = day_range(start, end)

    try:
        events = journal.recent(project)
    except RuntimeError:
        return []

    for month in months_between(start, end):
        events = events + journal.archived(month)

    return select_publishes(project, events, start, end)

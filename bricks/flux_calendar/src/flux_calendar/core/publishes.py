"""Publishes of a project between two dates, for the publish band of the calendar.

Journal events come from the hot log and from the monthly archives of the months shown (the hot log is rotated),
so one publish can be read twice: the selection keeps it once.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from flux_calendar.core.ports import Event

# The month view scrolls about 19 months; this only bounds a bad request.
MAX_DAYS = 800


def day_range(start: str, end: str) -> tuple[str, str]:
    """(first day, last day) as YYYY-MM-DD, swapped when given backwards; ValueError on bad dates or a long range."""
    first_day = date.fromisoformat(start[:10])
    last_day = date.fromisoformat(end[:10])
    if last_day < first_day:
        first_day, last_day = last_day, first_day

    if (last_day - first_day).days > MAX_DAYS:
        raise ValueError(f"Plage trop longue (> {MAX_DAYS} jours)")

    return first_day.isoformat(), last_day.isoformat()


def months_between(start: str, end: str) -> list[str]:
    """The months touched by a day range: ["202609", "202610"] for 2026-09-12 .. 2026-10-03."""
    year, month = int(start[:4]), int(start[5:7])
    last = (int(end[:4]), int(end[5:7]))

    months: list[str] = []
    while (year, month) <= last:
        months.append(f"{year:04d}{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)

    return months


def select_publishes(project: str, events: Iterable[Event], start: str, end: str) -> list[Event]:
    """The publishes of *project* from *start* to *end* (inclusive), each once, oldest first.

    Each one is {id, date, time, user, file, dest_folder}.
    """
    seen: set[str] = set()
    publishes: list[Event] = []

    for event in events:
        if event.get("action") != "publish" or event.get("project") != project:
            continue

        day = str(event.get("date", ""))
        if not start <= day <= end:
            continue

        # Old events have no id: the day, time, user and file name one publish.
        key = str(event.get("id") or (day, event.get("time"), event.get("user"), event.get("file")))
        if key in seen:
            continue
        seen.add(key)

        publishes.append(
            {
                "id": key,
                "date": day,
                "time": event.get("time", ""),
                "user": event.get("user", ""),
                "file": event.get("file", ""),
                "dest_folder": event.get("dest_folder", ""),
            }
        )

    publishes.sort(key=_when)
    return publishes


def _when(publish: Event) -> tuple[str, str]:
    return publish["date"], publish["time"]

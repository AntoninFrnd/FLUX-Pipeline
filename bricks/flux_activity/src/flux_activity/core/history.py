"""How a polled log stays small: which entries stay hot and which move to monthly archives.

The journal and the mentions are polled by every client, so their weight must never drift. Once a log holds
more than max_events + slack entries, the newest max_events within max_days stay; the rest is archived by
the month of each entry and read only on demand ("load older history").
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from flux_activity.core.records import Entry, chronological_key

ARCHIVE_STEM_ACTIVITY = "activite"
ARCHIVE_STEM_MENTIONS = "chatMentions"

# Bucket of the entries without a usable date.
UNKNOWN_MONTH = "000000"


@dataclass(frozen=True)
class HistoryLimits:
    """Size of a hot log: rotate at max_events + slack, trim back to max_events within max_days."""

    max_events: int = 2000
    max_days: int = 30
    slack: int = 200


def needs_rotation(entry_count: int, limits: HistoryLimits) -> bool:
    """True when a log of *entry_count* entries is past its rotation threshold."""
    return entry_count > limits.max_events + limits.slack


def split_hot_cold(entries: list[Entry], limits: HistoryLimits, now: datetime) -> tuple[list[Entry], list[Entry]]:
    """(hot, cold): hot = the newest max_events entries within max_days, cold = everything else."""
    ordered = sorted(entries, key=chronological_key)
    beyond_count = ordered[: -limits.max_events]
    newest = ordered[-limits.max_events :]

    cutoff = (now - timedelta(days=limits.max_days)).strftime("%Y-%m-%d")
    hot: list[Entry] = []
    too_old: list[Entry] = []
    for entry in newest:
        if str(entry.get("date", "")) >= cutoff:
            hot.append(entry)
        else:
            too_old.append(entry)

    return hot, beyond_count + too_old


def by_month(entries: list[Entry]) -> dict[str, list[Entry]]:
    """*entries* grouped by the "YYYYMM" of their date (UNKNOWN_MONTH when undated)."""
    groups: dict[str, list[Entry]] = {}

    for entry in entries:
        date = str(entry.get("date", ""))
        month = date[:7].replace("-", "") if len(date) >= 7 else UNKNOWN_MONTH
        groups.setdefault(month, []).append(entry)

    return groups

"""Rules of the local send queue: one item per event and recipient, its retry wait and its expiry. Pure, no I/O.

Item: {"id", "created", "due", "next_try", "attempts", "recipient", "project", "event"}. The relay target (webhook) is
NOT stored: it is read at send time, so a changed channel applies to what is still queued. Items older than MAX_AGE_S
are dropped (relay down for a day = lost, never blocking).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from flux_runtime.json_files import JsonEntry

MAX_AGE_S = 24 * 3600
BACKOFF_BASE_S = 30
BACKOFF_MAX_S = 3600


def new_item(event: JsonEntry, recipient: str, *, now: float, delay_s: float = 0.0) -> JsonEntry:
    """One queue item: *event* for *recipient*, due after *delay_s* seconds."""
    return {
        "id": new_id(),
        "created": now,
        "due": now + max(0.0, delay_s),
        "next_try": 0.0,
        "attempts": 0,
        "recipient": recipient,
        "project": event.get("project", ""),
        "event": event,
    }


def new_id() -> str:
    """A short random id for a queue item or a shared bot DM."""
    return uuid.uuid4().hex[:12]


def expire(items: Sequence[JsonEntry], now: float) -> tuple[list[JsonEntry], int]:
    """(kept, dropped count): items older than MAX_AGE_S are dropped."""
    kept: list[JsonEntry] = []
    for item in items:
        age = now - float(item.get("created", 0))
        if age < MAX_AGE_S:
            kept.append(item)
    return kept, len(items) - len(kept)


def backoff(item: JsonEntry, now: float, retry_after: float = 0.0) -> None:
    """Mark a failed try: exponential wait, at least what the relay asked for."""
    item["attempts"] = int(item.get("attempts", 0)) + 1
    wait = min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** (item["attempts"] - 1))
    item["next_try"] = now + max(wait, retry_after)


def ready(item: JsonEntry, now: float) -> bool:
    """True when *item* is due and its retry wait is over."""
    return float(item.get("due", 0)) <= now and float(item.get("next_try", 0)) <= now


def next_wake(items: Sequence[JsonEntry], now: float) -> float | None:
    """Seconds until the earliest item may be sent, None when the queue is empty."""
    if not items:
        return None

    send_times: list[float] = []
    for item in items:
        due = float(item.get("due", 0))
        next_try = float(item.get("next_try", 0))
        send_times.append(max(due, next_try))
    return max(0.0, min(send_times) - now)

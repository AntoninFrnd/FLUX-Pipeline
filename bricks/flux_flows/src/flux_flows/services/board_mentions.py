"""board_mentions.py — @name in a new board comment -> phone notification (ADR 0075 n°3).
Who is named, and how they are told, is the host's business (ports.py, Mentions); a
notification never fails the write.
"""

from __future__ import annotations

from typing import Any, cast

from flux_runtime.logs import get_logger

from flux_flows.core.ports import plugged_ports

log = get_logger(__name__)


def notify_comments(ops: list[dict[str, Any]], author: str, project: str | None, page_label: str) -> int:
    """Notify the artists named in the NEW comments of *ops* (put without rid): count of notified comments."""
    if not project:
        return 0
    mentions = plugged_ports().mentions
    sent = 0
    for op in ops:
        fields = cast("dict[str, Any]", op.get("fields") or {})
        if op.get("op") != "put" or op.get("rid") or fields.get("type") != "comment":
            continue
        try:
            if mentions.notify(str(fields.get("text") or ""), author, project, page_label):
                sent += 1
        except Exception as exc:  # noqa: BLE001 - a phone notification never fails a board write
            log.warning("Notify for board comment skipped: %s", exc)
    return sent

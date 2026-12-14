"""Pure rules of the team chat: project names, @mentions, and edits / deletes merged into messages.

The chat log stays append-only (ADR 0084): an edit or a delete is one more record
{"id", "op": "edit" | "delete", "target", "user", "date", "time"} (+ "message" for an edit, + "from_discord"
when the Discord bridge copied it). Reading merges them: an edited message carries "edited", a deleted one
is left out.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from flux_activity.core.ports import Names
from flux_activity.core.records import Entry

EDIT = "edit"
DELETE = "delete"
OPS = (EDIT, DELETE)

# The channel of a message without one (the home chat writes none).
GENERAL_CHANNEL = "general"

PING_PATTERN = re.compile(r"@(\w+)")

# Who may be mentioned or notified in a restricted channel (user -> bool); None means everyone.
Audience = Callable[[str], bool]


def check_project_name(project: str | None) -> str:
    """The stripped project name; ValueError for an empty name or one that could leave the projects folder."""
    name = (project or "").strip()

    if not name or name in (".", "..") or any(character in name for character in "/\\:"):
        raise ValueError(f"invalid project name: {project!r}")

    return name


def parse_pings(text: str) -> list[str]:
    """The names written as @name in *text*, in order."""
    return PING_PATTERN.findall(text)


def mention_targets(
    text: str, author: str, users: list[str], names: Names, audience: Audience | None = None
) -> list[str]:
    """The real users @mentioned in *text*: known names only (a typo spams nobody), never the author.

    Matching ignores case, and an artist's old name still reaches them under their current name.
    """
    known = {user.lower(): user for user in users}
    for old, current in names.renamed().items():
        real = known.get(current.lower())
        if real:
            known.setdefault(old.lower(), real)

    targets: list[str] = []
    for ping in parse_pings(text):
        real = known.get(ping.lower())
        if not real or real in targets or names.same(real, author):
            continue
        if audience is not None and not audience(real):
            continue
        targets.append(real)

    return targets


def merge_chat(rows: list[Entry]) -> list[Entry]:
    """The messages of a chat log in file order, edits applied and deleted messages left out."""
    messages: dict[str, Entry] = {}
    order: list[str] = []

    for row in rows:
        op = row.get("op")

        if op in OPS:
            _apply_op(messages, row)
        elif op is None and row.get("id"):
            message_id = str(row["id"])
            if message_id not in messages:
                order.append(message_id)
            messages[message_id] = dict(row)

    return [messages[message_id] for message_id in order if not messages[message_id].get("deleted")]


def _apply_op(messages: dict[str, Entry], row: Entry) -> None:
    target = messages.get(str(row.get("target") or ""))
    if target is None:
        return

    if row.get("op") == EDIT:
        target["message"] = str(row.get("message") or "")
        target["edited"] = f"{row.get('date', '')} {row.get('time', '')}".strip()
    else:
        target["deleted"] = True

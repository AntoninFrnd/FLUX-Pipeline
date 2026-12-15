"""Rules of the team chat records (ADR 0077, 0084): channels, groups, reactions and pins.

Channels: a lead creates, renames (`title`, the key `name` that messages carry stays), describes (`topic`), makes
read only, groups and archives them. #general is always there, open to everyone, a text channel under its own name.
A new channel with the name of an archived one gets a suffixed key (lighting-2) and shows the name through `title`:
two live channels never show the same name.
Groups (`kind: group`) are free labels, like Discord categories; a channel points at its group's rid, so a rename
keeps it. A group may carry `access`: its channels without their own inherit it.
Access (ADR 0078, 0080): JSON text naming people and roles; empty = everyone. This is what the pipe shows and
notifies, not secrecy: the chat file stays readable on the share.
Reactions: one record per author and message. Pins: a lead pins a message.
"""

from __future__ import annotations

import re
from typing import Any

from flux_team.core.errors import TeamError
from flux_team.core.ports import AccessRule, Operation, Record

GENERAL = "general"
EMOJIS = ("like", "love", "laugh", "question", "check")
CHANNEL_TYPES = ("text", "voice", "forum", "announcement")
CHANNEL_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_LINK = 500
MAX_GROUP_NAME = 40
MAX_VOICE_STATUS = 120
MAX_USER_LIMIT = 99

# Kinds only a lead or a supervisor writes.
LEAD_KINDS = ("channel", "group", "pin")

# Fields of a team record, in the shape of a TOOL page data spec (ADR 0066), checked by the journal on write.
FIELDS: tuple[dict[str, Any], ...] = (
    {
        "id": "kind",
        "type": "select",
        "required": True,
        "options": [{"value": "channel"}, {"value": "group"}, {"value": "reaction"}, {"value": "pin"}],
    },
    {"id": "name", "type": "str"},  # channel key (messages carry it), group label
    {"id": "title", "type": "str"},  # channel: name shown when the key has a suffix
    {"id": "topic", "type": "text"},  # channel description
    {"id": "call_link", "type": "str"},  # https link of the channel's call, kept for old journals
    {"id": "archived", "type": "bool"},
    {"id": "access", "type": "text"},  # who sees the channel / group: JSON {users, roles}
    {"id": "type", "type": "select", "options": [{"value": kind} for kind in CHANNEL_TYPES]},
    {"id": "read_only", "type": "bool"},  # channel: only leads / supervisors post
    {"id": "user_limit", "type": "int"},  # voice channel: people at most (0 / empty = no limit)
    {"id": "voice_status", "type": "str"},  # voice channel: what is going on, one line
    {"id": "group", "type": "str"},  # channel: rid of its group record
    {"id": "order", "type": "float"},  # channel / group: position, lower first
    {"id": "target", "type": "str"},  # message id (reaction, pin)
    {"id": "emoji", "type": "select", "options": [{"value": emoji} for emoji in EMOJIS]},
)


def check_operation(operation: Operation, records: dict[str, Record], access: AccessRule) -> str:
    """The kind of record *operation* touches; raises TeamError on a malformed channel, group, link or target."""
    fields: dict[str, Any] = operation.get("fields") or {}
    current = records.get(str(operation.get("rid") or ""), {})
    kind = str(fields.get("kind") or current.get("kind") or "")
    if operation.get("op") != "put":
        return kind

    is_new = operation.get("rid") is None
    _check_values(fields)
    if kind == "channel":
        _check_channel(operation, fields, current, records, access)
    elif fields.get("access") not in (None, ""):
        _check_access(fields["access"], access)

    if fields.get("group") not in (None, ""):
        target = records.get(str(fields["group"]))
        if kind != "channel" or not target or target.get("kind") != "group":
            raise TeamError("groupe inconnu")

    if kind == "group" and (is_new or "name" in fields):
        _check_group_name(operation, fields.get("name"), records)

    if kind in ("reaction", "pin") and is_new and not fields.get("target"):
        raise TeamError(f"{kind} : message cible manquant")
    return kind


def is_read_only(record: Record | None) -> bool:
    """Only leads / supervisors post in it (read only flag or an announcement channel)."""
    if not record:
        return False
    return bool(record.get("read_only")) or record.get("type") == "announcement"


def channel_record(records: list[Record], channel: str | None) -> Record | None:
    """The record of *channel* (None = #general), or None when it has none."""
    name = channel or GENERAL
    for record in records:
        if record.get("kind") == "channel" and record.get("name") == name:
            return record
    return None


def shown_name(record: Record) -> str:
    """Name a channel shows: its title, else its key."""
    return str(record.get("title") or record.get("name") or "")


def effective_access(record: Record, groups: dict[str, Record]) -> str | None:
    """The access text that decides who sees a channel: its own, else its live group's. None = everyone."""
    if record.get("name") == GENERAL:
        return None

    # A channel with its own access, even an empty list, no longer follows its group.
    own = record.get("access")
    if own not in (None, ""):
        return str(own)

    group = groups.get(str(record.get("group") or ""))
    if group and not group.get("archived") and group.get("access") not in (None, ""):
        return str(group["access"])
    return None


def is_muted(muted: dict[str, list[str]], channel: str | None, records: list[Record]) -> bool:
    """True when *channel* (None = #general), or its group, is in the person's *muted* {channels, groups}."""
    name = channel or GENERAL
    if name in muted["channels"]:
        return True
    record = channel_record(records, name)
    return bool(record and record.get("group") and str(record["group"]) in muted["groups"])


def _check_values(fields: dict[str, Any]) -> None:
    if "call_link" in fields:
        _check_link(fields["call_link"])

    limit = fields.get("user_limit")
    if limit is not None and (
        not isinstance(limit, int) or isinstance(limit, bool) or not 0 <= limit <= MAX_USER_LIMIT
    ):
        raise TeamError(f"limite de personnes : 0 a {MAX_USER_LIMIT}")

    status = fields.get("voice_status")
    if status is not None and (not isinstance(status, str) or len(status) > MAX_VOICE_STATUS):
        raise TeamError(f"statut du vocal : {MAX_VOICE_STATUS} caracteres au plus")


def _check_link(value: object) -> None:
    # A call link opens in the system browser: https only, no spaces.
    if value in (None, ""):
        return
    if (
        not isinstance(value, str)
        or len(value) > MAX_LINK
        or not value.startswith("https://")
        or any(character.isspace() for character in value)
    ):
        raise TeamError("lien d'appel : une adresse https:// (Discord, Teams, Meet, Jitsi)")


def _check_access(value: object, access: AccessRule) -> None:
    if not isinstance(value, str):
        raise TeamError("acces du canal : texte JSON attendu")
    try:
        access.restricts(value)
    except ValueError as exc:
        raise TeamError(f"acces du canal : {exc}") from exc


def _check_channel(
    operation: Operation,
    fields: dict[str, Any],
    current: Record,
    records: dict[str, Record],
    access: AccessRule,
) -> None:
    is_general = (fields.get("name") or current.get("name")) == GENERAL
    if fields.get("access") not in (None, ""):
        if is_general:
            raise TeamError("#general est vu par toute l'equipe")
        _check_access(fields["access"], access)

    if is_general and (
        fields.get("title") not in (None, "", GENERAL)
        or fields.get("read_only")
        or fields.get("type") not in (None, "", "text")
    ):
        raise TeamError("#general garde son nom et reste un canal texte ouvert")

    is_new = operation.get("rid") is None
    if is_new:
        _check_new_channel_name(fields.get("name"), records)

    title = fields.get("title")
    if title not in (None, "") and (not isinstance(title, str) or not CHANNEL_NAME.match(title)):
        raise TeamError("canal : minuscules, chiffres, - ou _ (32 max)")

    # Creating, renaming or bringing a channel back out of the archive may give it a name a live channel shows.
    unarchived = "archived" in fields and fields.get("archived") is None
    if is_new or unarchived or "title" in fields:
        _check_shown_name_free(str(operation.get("rid") or ""), {**current, **fields}, records)


def _check_new_channel_name(name: object, records: dict[str, Record]) -> None:
    if not isinstance(name, str) or not CHANNEL_NAME.match(name):
        raise TeamError("canal : minuscules, chiffres, - ou _ (32 max)")
    for record in records.values():
        if record.get("kind") == "channel" and record.get("name") == name:
            raise TeamError(f"le canal #{name} existe deja", 409)


def _check_shown_name_free(rid: str, merged: Record, records: dict[str, Record]) -> None:
    if merged.get("archived"):
        return
    shown = shown_name(merged)
    if shown == GENERAL and merged.get("name") != GENERAL:
        raise TeamError(f"un canal #{shown} est deja actif : archive-le avant", 409)
    for record in records.values():
        is_other_live_channel = record.get("kind") == "channel" and not record.get("archived") and record["rid"] != rid
        if is_other_live_channel and shown_name(record) == shown:
            raise TeamError(f"un canal #{shown} est deja actif : archive-le avant", 409)


def _check_group_name(operation: Operation, name: object, records: dict[str, Record]) -> None:
    label = name.strip() if isinstance(name, str) else ""
    if not label or len(label) > MAX_GROUP_NAME:
        raise TeamError(f"groupe : un nom de 1 a {MAX_GROUP_NAME} caracteres")

    rid = str(operation.get("rid") or "")
    for record in records.values():
        is_other_live_group = record.get("kind") == "group" and not record.get("archived") and record["rid"] != rid
        if is_other_live_group and str(record.get("name") or "").strip().lower() == label.lower():
            raise TeamError(f"le groupe {label} existe deja", 409)

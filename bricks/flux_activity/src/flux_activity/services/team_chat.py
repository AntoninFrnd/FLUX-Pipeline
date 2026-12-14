"""The team chat of each project: post, edit, delete, read (ADR 0077 Team page, ADR 0084 Discord bridge).

The chat log is append-only: concurrent senders never overwrite each other, and an edit or a delete is one
more record (core.chat). A *path* argument (tests, tools) uses another log than the project's chat.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from flux_runtime.logs import get_logger

from flux_activity.core.chat import DELETE, EDIT, GENERAL_CHANNEL, Audience, check_project_name, merge_chat
from flux_activity.core.ports import FeedFiles, FeedStore, Names, with_current_names
from flux_activity.core.records import Entry, chronological_key, new_id, stamp
from flux_activity.services.mentions import Mentions

COLLECTION = "chat_log"

log = get_logger(__name__)


class TeamChat:
    """The project chats of one pipe; @mentions and phone calls go through the given Mentions."""

    def __init__(self, store: FeedStore, files: FeedFiles, names: Names, mentions: Mentions) -> None:
        self._store = store
        self._files = files
        self._names = names
        self._mentions = mentions

    def chat_file(self, project: str | None) -> Path:
        """The chat log of *project*.

        ValueError for an empty or unsafe name, FileNotFoundError when the project folder does not exist:
        a request can never write a chat outside its project.
        """
        name = check_project_name(project)
        path = self._files.project_chat(name)
        if not path.parent.is_dir():
            raise FileNotFoundError(f"project not found: {name}")
        return path

    def post(
        self,
        user: str,
        message: str,
        project: str | None = None,
        path: Path | None = None,
        *,
        channel: str | None = None,
        reply_to: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
        notify_all: bool = False,
        audience: Audience | None = None,
        via: str | None = None,
        discord: str | None = None,
        at: datetime | None = None,
        quiet: Audience | None = None,
    ) -> str | None:
        """Append a message to the chat of *project*; its id, None when it could not be written.

        Optional fields are stored only when given, so the home chat reads the same log: *channel*
        (absent = general), *reply_to* (a thread), *attachments* (files copied by the Team page), *via*
        (the artist whose team command made FLUX write it, ADR 0081), *discord* (the Discord message it
        copies: the bridge never sends it back). *at*: when it was written (Discord history copied by the
        bridge); such an old message never notifies. Every known @name gets an unread mention;
        *notify_all* (a call link) rings every artist the *audience* allows and *quiet* does not mute.
        """
        date, time = stamp(at or datetime.now())
        text = message.strip()
        entry: Entry = {"id": new_id(user, datetime.now()), "user": user, "message": text, "date": date, "time": time}
        _add_optional_fields(entry, channel, reply_to, attachments, via, discord)

        chat_file = path or self.chat_file(project)
        if not self._store.append_log(COLLECTION, str(chat_file), [entry]):
            log.error("Failed to write the team chat at %s", chat_file)
            return None

        message_id = str(entry["id"])
        if at is None:
            self._notify(user, message_id, text, date, time, project, notify_all, audience, quiet)
        return message_id

    def edit(
        self,
        user: str,
        msg_id: str,
        message: str,
        project: str | None = None,
        path: Path | None = None,
        *,
        from_discord: bool = False,
    ) -> str | None:
        """Change the text of a message (its author, or the bridge copying a Discord edit).

        Returns the id of the edit record, None when the text did not change. KeyError: unknown or
        deleted message; PermissionError: not the author; ValueError: an empty message without files.
        """
        chat_file = path or self.chat_file(project)
        current = self._current_message(chat_file, msg_id)
        if not from_discord and not self._names.same(current.get("user"), user):
            raise PermissionError("on ne modifie que ses propres messages")

        text = message.strip()
        if not text and not current.get("attachments"):
            raise ValueError("message vide")
        if text == str(current.get("message") or ""):
            return None

        return self._append_op(EDIT, user, msg_id, chat_file, from_discord, {"message": text})

    def delete(
        self,
        user: str,
        msg_id: str,
        project: str | None = None,
        path: Path | None = None,
        *,
        is_lead: bool = False,
        from_discord: bool = False,
    ) -> str | None:
        """Delete a message: its author, a lead, or the bridge copying a Discord delete.

        Returns the id of the delete record. KeyError: unknown or already deleted; PermissionError: not allowed.
        """
        chat_file = path or self.chat_file(project)
        current = self._current_message(chat_file, msg_id)
        if not (from_discord or is_lead or self._names.same(current.get("user"), user)):
            raise PermissionError("on ne supprime que ses propres messages (ou lead)")

        return self._append_op(DELETE, user, msg_id, chat_file, from_discord, {})

    def messages(self, limit: int = 100, project: str | None = None, path: Path | None = None) -> list[Entry]:
        """The last *limit* messages of *project*, oldest first, edits applied and deleted ones left out."""
        chat_file = path or self.chat_file(project)
        messages = merge_chat(self._store.read_log(COLLECTION, str(chat_file)))
        messages.sort(key=chronological_key)
        return [with_current_names(message, ("user",), self._names) for message in messages[-limit:]]

    def _notify(
        self,
        user: str,
        message_id: str,
        text: str,
        date: str,
        time: str,
        project: str | None,
        notify_all: bool,
        audience: Audience | None,
        quiet: Audience | None,
    ) -> None:
        """Mentions and the call notification of a new message: never fail a message already written."""
        try:
            self._mentions.record(user, message_id, text, date, time, project, audience=audience)
        except Exception as exc:  # noqa: BLE001  the message is written, a mention is best effort
            log.warning("Failed to record chat mentions: %s", exc)

        if not notify_all:
            return
        try:
            self._mentions.notify_everyone(user, text, project, audience, quiet)
        except Exception as exc:  # noqa: BLE001  a phone notification never fails a message
            log.warning("Notify everyone skipped: %s", exc)

    def _current_message(self, chat_file: Path, msg_id: str) -> Entry:
        for message in merge_chat(self._store.read_log(COLLECTION, str(chat_file))):
            if message.get("id") == msg_id:
                return message
        raise KeyError(msg_id)

    def _append_op(
        self, op: str, user: str, target: str, chat_file: Path, from_discord: bool, extra: dict[str, Any]
    ) -> str | None:
        moment = datetime.now()
        date, time = stamp(moment)
        entry: Entry = {"id": new_id(user, moment), "op": op, "target": target, "user": user}
        entry.update({"date": date, "time": time, **extra})
        if from_discord:
            entry["from_discord"] = True

        if not self._store.append_log(COLLECTION, str(chat_file), [entry]):
            return None
        return str(entry["id"])


def _add_optional_fields(
    entry: Entry,
    channel: str | None,
    reply_to: str | None,
    attachments: list[dict[str, Any]] | None,
    via: str | None,
    discord: str | None,
) -> None:
    if channel and channel != GENERAL_CHANNEL:
        entry["channel"] = channel
    if reply_to:
        entry["reply_to"] = reply_to
    if attachments:
        entry["attachments"] = attachments
    if via:
        entry["via"] = via
    if discord:
        entry["discord"] = discord

"""@mentions: an unread entry per artist named in a message, and the MENTIONS event for phone notifications.

Mentions are global per artist (one log for the pipe) and carry the project they were said in.
A *path* argument (tests, tools) reads another log than the pipe's mentions.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_activity.core.chat import Audience, mention_targets, parse_pings
from flux_activity.core.history import ARCHIVE_STEM_MENTIONS
from flux_activity.core.ports import MENTIONS, Emit, FeedFiles, FeedStore, Names, StatSignature, with_current_names
from flux_activity.core.records import Entry, chronological_key, entry_ids, is_read, stamp
from flux_activity.services.feeds import Feeds

COLLECTION = "mentions_log"

# Who can be mentioned: the artists of the pipe.
UserList = Callable[[], list[str]]

log = get_logger(__name__)


class Mentions:
    """The mentions of one pipe: its store, files, names, listeners and artists are given."""

    def __init__(self, store: FeedStore, files: FeedFiles, names: Names, emit: Emit, users: UserList) -> None:
        self._store = store
        self._files = files
        self._names = names
        self._emit = emit
        self._users = users
        self._feeds = Feeds(store, files)

    def record(
        self,
        from_user: str,
        msg_id: str,
        text: str,
        date: str | None = None,
        time: str | None = None,
        project: str | None = None,
        *,
        notify_kind: str = "mention",
        notify_detail: str = "",
        notify_entity: str = "",
        notify_text: str | None = None,
        audience: Audience | None = None,
    ) -> None:
        """Write an unread mention for each real artist @named in *text* and emit MENTIONS for them.

        *notify_kind* is "calendar" for calendar pings; the phone shows *notify_text* (default: the
        message) only when the project allows it (include_text).
        """
        if not parse_pings(text):
            return

        targets = mention_targets(text, from_user, self._users(), self._names, audience)
        if not targets:
            return

        if date is None or time is None:
            date, time = stamp(datetime.now())

        entries: list[Entry] = []
        for to_user in targets:
            entries.append(
                {
                    "id": f"{msg_id}_{to_user}",
                    "message_id": msg_id,
                    "to_user": to_user,
                    "from_user": from_user,
                    "text": text,
                    "date": date,
                    "time": time,
                    "project": project or "",
                    "read": False,
                }
            )

        log_file = self._files.mentions_log()
        if not self._feeds.append(COLLECTION, log_file, entries, ARCHIVE_STEM_MENTIONS):
            log.error("Failed to write the mentions at %s", log_file)

        self._emit(
            MENTIONS,
            {
                "from_user": from_user,
                "targets": targets,
                "project": project,
                "kind": notify_kind,
                "detail": notify_detail,
                "entity": notify_entity,
                "text": text if notify_text is None else notify_text,
            },
        )

    def notify_everyone(
        self,
        author: str,
        text: str,
        project: str | None,
        audience: Audience | None = None,
        quiet: Audience | None = None,
    ) -> None:
        """A phone notification to every artist but the author (a call posted in the chat).

        *quiet(user)* True: that artist muted the channel, no phone for them.
        """
        targets: list[str] = []
        for user in self._users():
            if self._names.same(user, author):
                continue
            if audience is not None and not audience(user):
                continue
            if quiet is not None and quiet(user):
                continue
            targets.append(user)

        if targets and project:
            payload = {
                "from_user": author,
                "targets": targets,
                "project": project,
                "kind": "mention",
                "detail": "appel",
                "entity": "chat",
                "text": text,
            }
            self._emit(MENTIONS, payload)

    def for_user(self, user: str, unread_only: bool = False, path: Path | None = None) -> list[Entry]:
        """The mentions addressed to *user*, newest first, each with its "read" flag."""
        mentions, _ = self.for_user_and_unread(user, unread_only, path)
        return mentions

    def for_user_and_unread(
        self, user: str, unread_only: bool = False, path: Path | None = None, sig: StatSignature | None = None
    ) -> tuple[list[Entry], int]:
        """(the mentions of `for_user`; how many of all *user*'s mentions are unread), in one read.

        Names compare case-insensitively, so a case mismatch never drops a notification.
        """
        log_file = path or self._files.mentions_log()
        entries = self._store.read_log(COLLECTION, str(log_file), sig=sig)
        read_ids = self._feeds.read_ids(log_file)

        mine = self._addressed_to(entries, user)
        unread = sum(1 for entry in mine if not is_read(entry, read_ids))

        shown: list[Entry] = []
        for entry in mine:
            read = is_read(entry, read_ids)
            if unread_only and read:
                continue
            current = with_current_names(entry, ("to_user", "from_user"), self._names)
            current["read"] = read
            shown.append(current)

        shown.sort(key=chronological_key, reverse=True)
        return shown, unread

    def _addressed_to(self, entries: list[Entry], user: str) -> list[Entry]:
        """The mentions written for *user*, names compared case-insensitively."""
        mine: list[Entry] = []
        for entry in entries:
            if self._names.same(entry.get("to_user"), user):
                mine.append(entry)
        return mine

    def mark_read(self, user: str, path: Path | None = None) -> bool:
        """Mark every mention addressed to *user* read."""
        log_file = path or self._files.mentions_log()
        entries = self._store.read_log(COLLECTION, str(log_file), fresh=True)
        mine = self._addressed_to(entries, user)
        return self._feeds.mark_read(log_file, entry_ids(mine), entry_ids(entries))

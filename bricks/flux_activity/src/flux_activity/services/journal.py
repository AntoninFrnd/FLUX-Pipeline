"""The project journal: what happened in the pipe (publishes, imports, errors), newest first.

Every soft reaches log_publish after a successful publish; it emits PUBLISH_DONE so the listeners of the
pipe (Flows event.on_publish, phone notifications) react. A listener never changes the publish.
A *path* argument (tests, tools) reads or writes another log than the pipe's journal.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_activity.core.history import ARCHIVE_STEM_ACTIVITY
from flux_activity.core.ports import PUBLISH_DONE, Emit, FeedFiles, FeedStore, Names, StatSignature, with_current_names
from flux_activity.core.records import Entry, chronological_key, entry_ids, is_read, new_id, portable_path, stamp
from flux_activity.services.feeds import Feeds

COLLECTION = "activity_log"

log = get_logger(__name__)


class Journal:
    """The journal of one pipe: its store, files, artist names and event listeners are given."""

    def __init__(self, store: FeedStore, files: FeedFiles, names: Names, emit: Emit) -> None:
        self._store = store
        self._files = files
        self._names = names
        self._emit = emit
        self._feeds = Feeds(store, files)

    def log_event(
        self,
        user: str,
        action: str,
        project: str,
        filename: str | None = None,
        path: Path | None = None,
        dest_folder: Path | str | None = None,
        text: str = "",
    ) -> bool:
        """Append one event: *action* "publish", "import", "connect", "update" or "error".

        *dest_folder* is where the file went, stored portable so the notification can open it on any
        workstation. *text* is what was said, for a comment. Returns True when the event was written.
        """
        moment = datetime.now()
        date, time = stamp(moment)
        entry: Entry = {
            "id": new_id(user, moment),
            "user": user,
            "action": action,
            "project": project,
            "file": filename or "",
            "dest_folder": portable_path(dest_folder, self._files.flux_root()),
            "date": date,
            "time": time,
            "read": False,
        }
        if text:
            entry["text"] = text

        log_file = path or self._files.activity_log()
        written = self._feeds.append(COLLECTION, log_file, [entry], ARCHIVE_STEM_ACTIVITY)
        if not written:
            log.error("Failed to write the activity journal at %s", log_file)
        return written

    def log_publish(
        self, user: str, filename: str, project: str, dest_folder: Path | str | None = None, soft: str = ""
    ) -> bool:
        """Log a publish and tell the listeners. *soft* (maya, houdini...) feeds the Flows OnPublish filter;
        empty means the listener deduces it from the extension."""
        written = self.log_event(user, "publish", project, filename, dest_folder=dest_folder)
        payload = {"user": user, "filename": filename, "project": project, "dest_folder": dest_folder, "soft": soft}
        self._emit(PUBLISH_DONE, payload)
        return written

    def events(
        self,
        limit: int = 50,
        user: str | None = None,
        action: str | None = None,
        project: str | None = None,
        path: Path | None = None,
    ) -> list[Entry]:
        """The newest *limit* events matching the filters, under the artists' current names."""
        entries = self._read(path)
        matching = self._filtered(entries, user, action, project)
        return [with_current_names(entry, ("user",), self._names) for entry in matching[:limit]]

    def events_and_unread(
        self,
        limit: int = 50,
        user: str | None = None,
        action: str | None = None,
        project: str | None = None,
        path: Path | None = None,
        sig: StatSignature | None = None,
    ) -> tuple[list[Entry], int]:
        """(the events of `events`, each with its "read" flag; the unread count of the whole log), one read.

        *sig* is the stat the caller already took for its ETag, so the cache does not stat again.
        """
        log_file = path or self._files.activity_log()
        entries = self._store.read_log(COLLECTION, str(log_file), sig=sig)
        read_ids = self._feeds.read_ids(log_file)
        unread = sum(1 for entry in entries if not is_read(entry, read_ids))

        shown: list[Entry] = []
        for entry in self._filtered(entries, user, action, project)[:limit]:
            current = with_current_names(entry, ("user",), self._names)
            current["read"] = is_read(entry, read_ids)
            shown.append(current)

        return shown, unread

    def mark_read(self, event_id: str, path: Path | None = None) -> bool:
        """Mark one event read; False when it is not in the hot log."""
        log_file = path or self._files.activity_log()
        live_ids = entry_ids(self._store.read_log(COLLECTION, str(log_file), fresh=True))
        if event_id not in live_ids:
            return False
        return self._feeds.mark_read(log_file, {event_id}, live_ids)

    def mark_all_read(self, path: Path | None = None) -> bool:
        """Mark every event of the hot log read."""
        log_file = path or self._files.activity_log()
        live_ids = entry_ids(self._store.read_log(COLLECTION, str(log_file), fresh=True))
        return self._feeds.mark_read(log_file, live_ids, live_ids)

    def _read(self, path: Path | None) -> list[Entry]:
        return self._store.read_log(COLLECTION, str(path or self._files.activity_log()))

    def _filtered(self, entries: list[Entry], user: str | None, action: str | None, project: str | None) -> list[Entry]:
        """Entries matching every given filter, newest first."""
        matching = entries
        if user:
            same_user: list[Entry] = []
            for entry in matching:
                if self._names.same(entry.get("user"), user):
                    same_user.append(entry)
            matching = same_user
        if action:
            matching = [entry for entry in matching if entry.get("action") == action]
        if project:
            matching = [entry for entry in matching if entry.get("project") == project]
        return sorted(matching, key=chronological_key, reverse=True)

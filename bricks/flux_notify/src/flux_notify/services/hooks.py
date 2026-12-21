"""The entry points of notify, one per event source: mentions, production changes, publishes.

Each one returns at once: the work (reading accounts, the production document) runs in a daemon thread and never
raises. Who receives a publish reuses the personal feed filter of ADR 0045 (the host's PublishFeed), aliases included.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence

from flux_runtime.json_files import JsonEntry
from flux_runtime.logs import get_logger

from flux_notify.core.events import make_event, production_changes
from flux_notify.core.json_shapes import entry, rows
from flux_notify.core.ports import People, PublishFeed
from flux_notify.services.discord_bot import notify_enabled
from flux_notify.services.dispatcher import Dispatcher

log = get_logger(__name__)


def in_background(work: Callable[[], object], name: str) -> None:
    """Run *work* in a daemon thread that logs and swallows its errors (a notification never fails an action)."""
    if not notify_enabled():
        return

    def run() -> None:
        try:
            work()
        except Exception as exc:  # noqa: BLE001 - thread boundary: a notification never fails an action
            log.warning("notify hook %s skipped: %s", name, exc)

    threading.Thread(target=run, name="flux-notify-hook", daemon=True).start()


def mention_event(
    from_user: str,
    targets: Sequence[str],
    project: str,
    kind: str = "mention",
    detail: str = "",
    entity: str = "",
    text: str = "",
) -> JsonEntry:
    """The event of a chat @mention or a calendar ping."""
    where = entity or ("chat" if kind == "mention" else "")
    return make_event(kind, project, from_user, where, detail, list(targets), text=text)


def production_events(project: str, previous: JsonEntry, new: JsonEntry, author: str) -> list[JsonEntry]:
    """The task / retake events of one production save."""
    return production_changes(previous, new, project=project, author=author)


def publish_recipients(
    feed: PublishFeed, people: People, user: str, filename: str, project: str
) -> tuple[JsonEntry, list[str]]:
    """(event, names) for one publish: every account with a phone channel whose personal feed would show it."""
    activity: JsonEntry = {"project": project, "file": filename, "action": "publish", "user": user}
    entity, step = feed.describe(project, filename, user)
    try:
        production = feed.production(project)
    except Exception:  # noqa: BLE001 - host data boundary: no production = favorites only
        production = {}
    names: list[str] = []
    for name in people.names():
        data = people.read(name)
        prefs = entry(data.get("notify"))
        if prefs.get("channel") in (None, "", "none"):
            continue  # no phone channel: skip the costly filter
        stored_favorites = rows(entry(data.get("production")).get("favorites"))
        favorites = [str(favorite) for favorite in stored_favorites if isinstance(favorite, str)]
        if feed.shows(activity, project, favorites, production, name):
            names.append(name)
    event = make_event("publish", project, user, entity.strip("/"), step, names)
    return event, names


def dispatch_publish(
    dispatcher: Dispatcher, feed: PublishFeed, people: People, user: str, filename: str, project: str
) -> None:
    """Queue the publish event when someone should hear of it."""
    event, names = publish_recipients(feed, people, user, filename, project)
    if names:
        dispatcher.enqueue(event)

"""Public door of notify: the only module other code imports from features.notify.

The engine is the flux_notify brick (bricks/flux_notify): phone messages (Discord DM from the project's bot, or the
webhook, ADR 0062, 0073, 0091) when someone is mentioned, a task changes or a file is published, through a local
queue that retries; the Discord bots of this PC and their headless process (ADR 0076, 0082). This door plugs into it
what only the FLUX backend knows: the project setup folders (core.paths), the accounts and their User.json, the
mention feed, the calendar, the production document and the roles, the logged-in user, and how this install starts
its headless bot.

The kit is built at each call, so a test that patches core.paths, core.config, a feature door or `machine_files` is
followed. The hook names are the ones callers used before the brick existed.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path
from typing import cast

from flux_notify import (
    HEADLESS_FLAG,
    PROCESS,
    PROJECT_DEFAULTS,
    HostPorts,
    JsonEntry,
    MachineFiles,
    NotifyKit,
    SecretError,
    assemble,
    check_token,
    host_name,
    machine_folder,
    notify_enabled,
    public_project,
)
from flux_notify.core.bot_texts import invite_url
from flux_notify.core.settings import has_channel, is_linked
from flux_notify.infrastructure.machine_files import OutboxFile
from flux_notify.services.hooks import dispatch_publish, in_background, mention_event, production_events
from flux_runtime.logs import get_logger

__all__ = [
    "PROJECT_DEFAULTS",
    "SecretError",
    "bot_status",
    "check_token",
    "has_channel",
    "host_name",
    "is_linked",
    "kick_dispatch",
    "kit",
    "load_outbox",
    "machine_files",
    "notify_enabled",
    "on_mentions",
    "on_production",
    "on_publish",
    "public_project",
    "run_discord_bot_cli",
    "start_discord_bots",
    "stop_discord_bots",
]

log = get_logger(__name__)

# backend/: the dev headless bot runs backend/main.py with the flag.
BACKEND = Path(__file__).resolve().parents[2]


def kit() -> NotifyKit:
    """The notify services on FLUX's ports, for one call."""
    ports = HostPorts(
        setup=_FLUX,
        people=_FLUX,
        accounts=_FLUX,
        mentions=_FLUX,
        calendar=_FLUX,
        board=_FLUX,
        publish_feed=_FLUX,
        production_changed=_production_changed,
        current_user=_current_user,
        headless_command=_headless_command,
    )
    return assemble(ports, machine_files(), os.environ)


def machine_files() -> MachineFiles:
    """This PC's notify files (%APPDATA%/FluxPipeline): the queue, the bot tokens, the bot lock."""
    return MachineFiles(machine_folder(os.environ))


# ── Hooks: one per event source, each returns at once and never raises ───────


def on_mentions(
    from_user: str,
    targets: list[str],
    project: str | None,
    kind: str = "mention",
    detail: str = "",
    entity: str = "",
    text: str = "",
) -> None:
    """MENTIONS event of features.activity (chat @mention, calendar ping): DM the people named."""
    if not targets or not project:
        return
    dispatcher = kit().dispatcher
    event = mention_event(from_user, targets, project, kind, detail, entity, text)
    in_background(lambda: dispatcher.enqueue(event), "on_mentions")


def on_production(project: str, previous: JsonEntry, new: JsonEntry, author: str) -> None:
    """A production save (routers/production): the new assignees and the retakes."""
    dispatcher = kit().dispatcher

    def run() -> None:
        for event in production_events(project, previous, new, author):
            dispatcher.enqueue(event)

    in_background(run, "on_production")


def on_publish(user: str, filename: str, project: str) -> None:
    """PUBLISH_DONE event of features.activity: everyone whose personal feed shows it (ADR 0045)."""
    current = kit()
    in_background(
        lambda: dispatch_publish(current.dispatcher, current.publish_feed, current.people, user, filename, project),
        "on_publish",
    )


# ── Queue and bots of this PC ─────────────────────────────────────────────────


def kick_dispatch() -> None:
    """Wake the send worker (the app drains the queue at launch)."""
    kit().dispatcher.kick()


def load_outbox() -> list[JsonEntry]:
    """The items waiting in this PC's send queue."""
    return OutboxFile(machine_files().queue).load()


def start_discord_bots() -> list[str]:
    """Start every bot whose token is on this PC; returns the running ones."""
    return kit().host.start_all()


def stop_discord_bots() -> None:
    """Stop every bot of this process."""
    kit().host.stop_all()


def bot_status(project: str, settings: JsonEntry, now: float) -> JsonEntry:
    """What the settings page shows of the project's bot.

    hosted_here = the token is on this PC (the bot may run in this FLUX or headless, ADR 0076). Several PCs may hold
    it (ADR 0082): host = the one answering now (else the first that registered the bot), candidates = the others.
    """
    info = settings.get("discord_bot")
    if not isinstance(info, dict) or not info:
        return {"configured": False}
    bot = cast("dict[str, object]", info)
    current = kit()
    host_now = current.store.bot_host_now(project, now)
    holder = current.process_lock.holder() or {}
    return {
        "configured": True,
        "name": bot.get("name", ""),
        "host": host_now or bot.get("host", ""),
        "hosted_here": project in current.vault.projects(),
        "online": bool(host_now),
        "is_host": PROCESS.bots.is_host(project),
        "this_pc": host_name(),
        "candidates": [host for host in current.store.bot_candidates(project, now) if host != host_now],
        "invite_url": invite_url(str(bot.get("app_id", ""))),
        "background": current.shortcut.enabled(),
        "runs_in": holder.get("mode", ""),
    }


def run_discord_bot_cli() -> int:
    """Entry of `main.py --discord-bot`: host this PC's bots without HTTP or window (ADR 0076)."""
    try:
        from core import config  # noqa: PLC0415 - read at call time, the headless process has its own config

        user = config.get("username")
        if user:
            config.set_current_user(user)
    except Exception as exc:  # noqa: BLE001 - process boundary: the bot needs no user to answer
        log.warning("headless discord bot: config not read: %s", exc)
    PROCESS.mode = "headless"
    current = kit()
    try:
        return current.host.run_headless()
    finally:
        current.process_lock.release()


# ── FLUX's side of the ports, read at call time ───────────────────────────────


class _FluxPorts:
    """SetupFiles, People, Accounts, Mentions, Calendar, TaskBoard and PublishFeed on the FLUX features."""

    def path(self, project: str, name: str) -> Path:
        """*name* in the setup folder of *project*."""
        from core import paths  # noqa: PLC0415 - read at call time, tests patch it
        from core.project_setup import setup_path  # noqa: PLC0415

        return Path(setup_path(paths.get_project_path(project), name))

    def names(self) -> list[str]:
        """Every FLUX account."""
        from utils.user_utils import list_users  # noqa: PLC0415

        return [str(name) for name in list_users()]

    def read(self, name: str) -> JsonEntry:
        """The User.json of *name*."""
        from utils.user_utils import read_user_data  # noqa: PLC0415

        return read_user_data(name) or {}

    def write(self, name: str, data: JsonEntry) -> bool:
        """Store the User.json of *name*."""
        from utils.user_utils import write_user_data  # noqa: PLC0415

        return bool(write_user_data(name, data))

    def aliases(self) -> dict[str, str]:
        """The alias table of renamed accounts."""
        from features.accounts.api import load_aliases  # noqa: PLC0415

        return load_aliases()

    def resolve(self, name: str, aliases: dict[str, str]) -> str | None:
        """The current account of *name*."""
        from features.accounts.api import resolve_user  # noqa: PLC0415

        return resolve_user(name, aliases)

    def same(self, first: str, second: str, aliases: dict[str, str] | None = None) -> bool:
        """True when both names are the same person."""
        from features.accounts.api import same_user  # noqa: PLC0415

        return same_user(first, second, aliases)

    def unread(self, user: str) -> list[JsonEntry]:
        """The unread mentions of *user*."""
        from features.activity.api import get_mentions  # noqa: PLC0415

        return get_mentions(user, unread_only=True)

    def ping(self, author: str, text: str, project: str, *, kind: str, detail: str, entity: str, title: str) -> None:
        """Record a mention by *author*: its @names are notified, as from the app."""
        from features.activity.api import record_mentions  # noqa: PLC0415

        record_mentions(
            author,
            f"cal_{datetime.now().strftime('%H%M%S%f')}",
            text,
            project=project,
            notify_kind=kind,
            notify_detail=detail,
            notify_entity=entity,
            notify_text=title,
        )

    def items(self, project: str) -> list[JsonEntry]:
        """The stored calendar items of *project*."""
        from features.calendar.api import load_calendar  # noqa: PLC0415

        return load_calendar(project)["items"]

    def resolved(self, project: str) -> list[JsonEntry]:
        """The calendar items of *project* with their computed status."""
        from features.calendar.api import resolve_calendar_items  # noqa: PLC0415

        return resolve_calendar_items(self.items(project))

    def respond(
        self, project: str, item_id: str, user: str, action: str, start: str | None, end: str | None
    ) -> JsonEntry:
        """Answer a calendar proposal as *user* and save the calendar."""
        from features.calendar import api as calendar  # noqa: PLC0415

        data = calendar.load_calendar(project)
        item = calendar.respond_to_proposal(data, item_id, user, action, start, end)
        calendar.save_calendar(project, data)
        return item

    def role(self, project: str, user: str) -> str | None:
        """The role of *user* in *project*."""
        from features.roles import api as roles_api  # noqa: PLC0415

        return roles_api.role_of(project, user)

    def can_validate(self, role: str) -> bool:
        """Leads and supervisors approve or refuse a task."""
        from features.roles import api as roles_api  # noqa: PLC0415

        return role in (roles_api.LEAD, roles_api.SUPERVISOR)

    def load(self, project: str) -> JsonEntry:
        """The production document of *project*."""
        from features.production.api import load_production  # noqa: PLC0415

        return load_production(project) or {}

    def update(self, entity: JsonEntry, key: str, patch: JsonEntry) -> None:
        """Patch one step detail of *entity* in place."""
        from features.production.api import update_step_detail  # noqa: PLC0415

        update_step_detail(entity, key, patch)

    def save(self, project: str, production: JsonEntry) -> bool:
        """Store the production document."""
        from features.production.api import save_production  # noqa: PLC0415

        return bool(save_production(project, production))

    def describe(self, project: str, filename: str, user: str) -> tuple[str, str]:
        """(entity, step) of a published file, ("", "") when its name is not a FLUX publish."""
        from features.activity.api import publish_entity  # noqa: PLC0415
        from features.production.api import parse_publish_event  # noqa: PLC0415

        activity = {"project": project, "file": filename, "action": "publish", "user": user}
        parsed = parse_publish_event(activity)
        if not parsed:
            return "", ""
        return str(publish_entity(parsed)), str(parsed.get("step", ""))

    def production(self, project: str) -> JsonEntry:
        """The production document of *project*, {} when there is none."""
        return self.load(project)

    def shows(self, activity: JsonEntry, project: str, favorites: list[str], production: JsonEntry, name: str) -> bool:
        """True when the personal feed of *name* shows *activity* (ADR 0045)."""
        from features.activity.api import assignments, reason_for  # noqa: PLC0415

        return bool(reason_for(activity, project=project, favorites=favorites, assigned=assignments(production, name)))


_FLUX = _FluxPorts()


def _production_changed(project: str, previous: JsonEntry, new: JsonEntry, author: str) -> None:
    # Looked up at call time: a test that patches the door's on_production sees the DM button's change.
    on_production(project, previous, new, author)


def _current_user() -> str:
    from core import config  # noqa: PLC0415 - read at call time

    return str(config.get_current_user() or "")


def _headless_command() -> tuple[str, list[str], str]:
    # Frozen exe: flux_backend.exe --discord-bot. Dev: pythonw (no console) backend/main.py --discord-bot.
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return str(exe), [HEADLESS_FLAG], str(exe.parent)
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.is_file() else Path(sys.executable)
    return str(exe), [str(BACKEND / "main.py"), HEADLESS_FLAG], str(BACKEND)

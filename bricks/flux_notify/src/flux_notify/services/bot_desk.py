"""What the bot answers and writes: slash commands, the buttons of a DM and their clicks (ADR 0073, 0091).

The buttons are built on the PC that sends the DM; a click reaches the bot host only (interactions come through its
Gateway). The host writes the change with the host's own functions (production, calendar), as the FLUX account
linked to the clicking Discord account by /link, then the same side effects as the app: the production hook (a new
assignee is notified), the ping back to the calendar author. Nothing here touches a render or a farm job.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Iterable, Sequence

from flux_runtime.json_files import JsonEntry
from flux_runtime.logs import get_logger

from flux_notify.core import bot_texts, dm_buttons
from flux_notify.core.events import clip
from flux_notify.core.json_shapes import entry
from flux_notify.core.ports import Accounts, Calendar, Mentions, People, ProductionChanged, TaskBoard
from flux_notify.services.settings_store import NotifyStore

log = get_logger(__name__)


class BotDesk:
    """Slash command answers, DM buttons and their clicks, on the host's ports."""

    def __init__(
        self,
        store: NotifyStore,
        people: People,
        accounts: Accounts,
        mentions: Mentions,
        calendar: Calendar,
        board: TaskBoard,
        production_changed: ProductionChanged,
    ) -> None:
        self.store = store
        self.people = people
        self.accounts = accounts
        self.mentions = mentions
        self.calendar = calendar
        self.board = board
        self.production_changed = production_changed

    # ── slash commands ────────────────────────────────────────────────────────

    def answer(self, project: str, command: str, discord_id: str, now: float, discord_name: str = "") -> str:
        """The text of a slash command answer."""
        if command == "link":
            code = bot_texts.new_code()
            if not self.store.add_link_code(project, code, discord_id, now, discord_name):
                return bot_texts.CODE_NOT_SAVED
            return bot_texts.link_reply(code)
        if command not in ("mentions", "calendar"):
            return bot_texts.UNKNOWN_COMMAND

        user = self.store.user_for_discord(discord_id)
        if not user:
            return bot_texts.NOT_LINKED
        if command == "mentions":
            return bot_texts.mentions_reply(project, self.mentions.unread(user))

        mine: list[JsonEntry] = []
        for item in self.calendar.resolved(project):
            owner = str(item.get("owner") or "")
            if self.accounts.same(owner, user):
                mine.append(item)
        return bot_texts.calendar_reply(project, mine, time.strftime("%Y-%m-%d", time.localtime(now)))

    # ── buttons (sending side, any PC) ────────────────────────────────────────

    def components_for(self, events: Sequence[JsonEntry], recipient: str) -> list[JsonEntry]:
        """Action rows for the DM of *recipient*; [] unless it holds one actionable event."""
        if len(events) != 1:
            return []
        event = events[0]
        try:
            if event.get("type") in ("task", "retake"):
                return dm_buttons.task_components(event, self.people.names())
            if event.get("type") == "calendar" and event.get("detail") == "proposal":
                item = self.calendar_item_for(event, recipient)
                return dm_buttons.calendar_components(event.get("project", ""), item) if item else []
        except Exception as exc:  # noqa: BLE001 - host data boundary: no buttons is never an error
            log.warning("notify buttons skipped: %s", exc)
        return []

    def calendar_item_for(self, event: JsonEntry, recipient: str) -> JsonEntry | None:
        """The proposal *event* is about: proposed to *recipient* by the event author, same dates (and same title
        when the event carries it). The newest one when several match."""
        span = str(event.get("entity") or "")
        title = str(event.get("text") or "")
        found: list[JsonEntry] = []
        for item in self.calendar.items(event.get("project", "")):
            if not isinstance(item, dict) or item.get("status") != "proposed":
                continue
            if span and dm_buttons.item_span(item) != span:
                continue
            if title and clip(str(item.get("title") or "")) != title:  # the event text is the clipped title
                continue
            owner_ok = self.accounts.same(str(item.get("owner") or ""), recipient)
            if owner_ok and self.accounts.same(str(item.get("created_by") or ""), event.get("author", "")):
                found.append(item)
        if not found:
            return None
        return max(found, key=lambda item: str(item.get("created_at") or ""))

    # ── a click (bot host) ────────────────────────────────────────────────────

    def click(self, project: str, discord_id: str, custom_id: str, values: list[str] | None = None) -> tuple[str, bool]:
        """Apply a click. Returns (answer, done).

        done = the change is written (the DM loses its buttons and shows the answer); not done = an ephemeral answer,
        the buttons stay.
        """
        button = dm_buttons.parse_id(custom_id)
        if button is None:
            return "Bouton inconnu.", False
        if button.project_key != dm_buttons.project_key(project):
            return "Ce bouton appartient a un autre projet.", False
        user = self.store.user_for_discord(discord_id)
        if not user:
            return bot_texts.NOT_LINKED, False
        value = str((values or [""])[0] or "")
        try:
            if button.op in dm_buttons.TASK_STATUS or button.op == "give":
                return self._task(project, user, button, value), True
            return self._calendar(project, user, button.op, button.a, value), True
        except (ValueError, PermissionError) as exc:  # the host's calendar errors included
            return f"FLUX a refuse : {exc}", False

    def _task(self, project: str, user: str, button: dm_buttons.ButtonId, value: str) -> str:
        role = self.board.role(project, user)
        if role is None:
            raise PermissionError("compte sans role dans ce projet")
        if button.op in dm_buttons.TASK_STATUS and not self.board.can_validate(role):
            raise PermissionError("reserve au lead ou au superviseur du projet")

        production = self.board.load(project)
        previous = copy.deepcopy(production)
        entity, label = dm_buttons.find_entity(production, button.a)
        details = entry(entity.get("step_details"))
        key = button.b
        stored = _same_text(details, key)
        if stored is None:
            raise ValueError(f"step {key} introuvable sur {label}")

        if button.op == "give":
            artist = _same_text(self.people.names(), value)
            if not artist:
                raise ValueError(f"artiste inconnu : {value}")
            self.board.update(entity, stored, {"assignee": artist})
            answer = f"Donne a {artist} par {user} : {label} {key}"
        else:
            self.board.update(entity, stored, {"status": dm_buttons.TASK_STATUS[button.op]})
            verdict = "Valide" if button.op == "ok" else "Refuse (retake)"
            answer = f"{verdict} par {user} : {label} {key}"
        if not self.board.save(project, production):
            raise ValueError("ecriture de production.json impossible, reessaie")

        self.production_changed(project, previous, production, user)  # new assignee notified, as in the app
        log.info("discord button %s on %s by %s", button.op, project, user)
        return answer

    def _calendar(self, project: str, user: str, op: str, item_id: str, value: str) -> str:
        start = end = None
        if op == "post":
            days = dm_buttons.postpone_days(value)
            current = next((item for item in self.calendar.items(project) if item.get("id") == item_id), None)
            if current is None:
                raise ValueError("engagement introuvable")
            start, end = dm_buttons.shifted(current, days)

        item = self.calendar.respond(project, item_id, user, dm_buttons.CALENDAR_ACTION[op], start, end)
        span = dm_buttons.item_span(item)
        words = dm_buttons.CALENDAR_WORDS[op]
        # Same ping back to the author as the calendar's own answer route.
        author = item.get("created_by")
        if author and not self.accounts.same(str(author), user):
            try:
                self.mentions.ping(
                    user,
                    f"@{author} {words} : {item['title']} ({span})",
                    project,
                    kind="calendar",
                    detail=dm_buttons.CALENDAR_ACTION[op],
                    entity=span,
                    title=str(item["title"]),
                )
            except Exception as exc:  # noqa: BLE001 - the answer is saved, the ping is a bonus
                log.warning("calendar ping after a Discord button skipped: %s", exc)
        log.info("discord button %s on %s by %s", op, project, user)
        return f"{user} {words} : {item['title']} ({span})"


def _same_text(names: Iterable[str], wanted: str) -> str | None:
    """The first of *names* equal to *wanted* whatever the case, None when there is none."""
    for name in names:
        if name.lower() == wanted.lower():
            return name
    return None

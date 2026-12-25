"""Queue notify events for their recipients, then group and send them.

enqueue(event): one queue item per recipient (aliases resolved, author dropped, muted types dropped). mention / task /
retake are due now, publish / calendar after the project's digest delay. flush(): every ready item of one person goes
out as ONE message on that person's channel; a worker thread (started on demand, ends when the queue is empty) calls
it. Nothing here ever raises into the action of the artist (ADR 0062). Channel (ADR 0091): the project's bot DM for a
linked account, the webhook as fallback while the bot is offline (ADR 0073).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence

from flux_runtime.json_files import JsonEntry
from flux_runtime.logs import get_logger

from flux_notify.core import queue_rules, settings
from flux_notify.core.events import IMMEDIATE, format_digest
from flux_notify.core.json_shapes import rows
from flux_notify.core.ports import Accounts, CurrentUser
from flux_notify.infrastructure.machine_files import QUEUE_LOCK, OutboxFile
from flux_notify.infrastructure.relay_http import SendResult, send_webhook
from flux_notify.services.discord_bot import BotRegistry, notify_enabled, send_dm
from flux_notify.services.settings_store import NotifyStore

log = get_logger(__name__)

IDLE_POLL_S = 60.0
OUTCOMES = ("sent", "held", "retry", "dropped", "no_channel", "expired", "waiting")
TEST_TEXT = "Test FLUX : les notifications arrivent ici."

# Buttons of a one-event DM, for a recipient (BotDesk.components_for).
Buttons = Callable[[Sequence[JsonEntry], str], list[JsonEntry]]


class Dispatcher:
    """Queue and send, on the host's ports."""

    def __init__(
        self,
        store: NotifyStore,
        outbox: OutboxFile,
        accounts: Accounts,
        bots: BotRegistry,
        buttons: Buttons,
        current_user: CurrentUser,
    ) -> None:
        self.store = store
        self.outbox = outbox
        self.accounts = accounts
        self.bots = bots
        self.buttons = buttons
        self.current_user = current_user

    # ── enqueue ───────────────────────────────────────────────────────────────

    def recipients_of(self, event: JsonEntry, aliases: dict[str, str] | None = None) -> list[str]:
        """The accounts that receive *event*: aliases resolved, the author dropped, no duplicate."""
        table = self.accounts.aliases() if aliases is None else aliases
        found: list[str] = []
        for name in rows(event.get("recipients")):
            who = str(self.accounts.resolve(str(name).strip(), table) or "").upper()
            if who and not self.accounts.same(who, event.get("author", ""), table) and who not in found:
                found.append(who)
        return found

    def enqueue(self, event: JsonEntry, *, now: float | None = None, start_worker: bool = True) -> int:
        """Queue *event* for each recipient. Returns the number of items queued; 0 on any error."""
        if not notify_enabled():
            return 0
        try:
            at = time.time() if now is None else now
            delay = 0.0
            if event.get("type") not in IMMEDIATE:
                delay = self.store.read_project(event.get("project", "")).get("digest_minutes", 5) * 60.0
            items: list[JsonEntry] = []
            for who in self.recipients_of(event):
                # A type this person muted is never queued for them.
                if settings.wants(self.store.read_user(who), event.get("type", "")):
                    items.append(queue_rules.new_item(event, who, now=at, delay_s=delay))
            if items and self.outbox.add(items):
                if start_worker:
                    self.kick()
                return len(items)
        except Exception as exc:  # noqa: BLE001 - host boundary: never fails the action that emitted the event
            log.warning("notify %s not queued: %s", event.get("type"), exc)
        return 0

    # ── flush ─────────────────────────────────────────────────────────────────

    def flush(self, now: float | None = None) -> dict[str, int]:
        """Send what is ready. Returns counts per outcome (for tests and the status route)."""
        at = time.time() if now is None else now
        stats: dict[str, int] = dict.fromkeys(OUTCOMES, 0)
        with QUEUE_LOCK:
            try:
                queued = self.outbox.read()
            except OSError as exc:
                # Taken for an empty queue, it would be written back empty: the next flush tries again.
                log.warning("notify queue unreadable, nothing sent: %s", exc)
                return stats
            items, stats["expired"] = queue_rules.expire(queued, at)
            groups: dict[tuple[str, str], list[JsonEntry]] = {}
            for item in items:
                if queue_rules.ready(item, at):
                    groups.setdefault((item.get("project", ""), item["recipient"]), []).append(item)
                else:
                    stats["waiting"] += 1
            done: set[str] = set()
            for (project, who), group in groups.items():
                try:
                    outcome = self._send_group(project, who, group, at)
                except Exception as exc:  # noqa: BLE001 - one person's failure never blocks the others
                    log.warning("notify flush error: %s", exc)
                    for item in group:
                        queue_rules.backoff(item, at)
                    outcome = "retry"
                stats[outcome] += len(group)
                if outcome in ("sent", "dropped", "no_channel"):
                    done.update(item["id"] for item in group)
            self.outbox.save([item for item in items if item["id"] not in done])
        return stats

    def send_test(self, project: str, who: str) -> JsonEntry:
        """Send a test message to *who* now (Parametres > User). Bypasses the queue."""
        project_settings = self.store.read_project(project) if project else dict(settings.PROJECT_DEFAULTS)
        prefs = self.store.read_user(who)
        if not settings.has_channel(prefs, project_settings):
            return {"ok": False, "reason": "no_channel"}
        result = self._via_bot(project, project_settings, prefs, TEST_TEXT, time.time()) if project else None
        if result is None:
            result = send_webhook(project_settings["discord_webhook"], TEST_TEXT, [prefs["discord_id"]])
        log.info("notify test via %s: %s", prefs["channel"], "sent" if result.ok else f"HTTP {result.status}")
        return {"ok": result.ok, "status": result.status, "channel": prefs["channel"]}

    def _send_group(self, project: str, who: str, items: list[JsonEntry], now: float) -> str:
        """Send one person's ready items. Returns sent | held | retry | dropped | no_channel."""
        project_settings = self.store.read_project(project)
        prefs = self.store.read_user(who)
        if not settings.has_channel(prefs, project_settings):
            return "no_channel"
        events = sorted((item["event"] for item in items), key=lambda event: event.get("at", 0))
        text = format_digest(
            events,
            project_settings.get("include_project", False),
            include_text=project_settings.get("include_text", True),
        )
        components: list[JsonEntry] = []
        if project_settings.get("discord_bot") and settings.is_linked(prefs):
            components = self.buttons(events, who)

        channel = "discord bot"
        result = self._via_bot(project, project_settings, prefs, text, now, components)
        if result is None:
            channel = "discord"
            hook = project_settings["discord_webhook"]
            if _webhook_cooldown.get(hook, 0.0) > now:
                for item in items:
                    item["next_try"] = _webhook_cooldown[hook]
                return "held"
            result = send_webhook(hook, text, [prefs["discord_id"]])
            if result.retry_after:
                _webhook_cooldown[hook] = now + result.retry_after

        types = ",".join(sorted({event.get("type", "?") for event in events}))
        if result.ok:
            log.info("notify %s via %s: sent (%d)", types, channel, len(items))
            return "sent"
        if result.permanent:
            log.warning("notify %s via %s: dropped, HTTP %s", types, channel, result.status)
            return "dropped"
        for item in items:
            queue_rules.backoff(item, now, result.retry_after)
        log.info("notify %s via %s: retry later, HTTP %s", types, channel, result.status)
        return "retry"

    def _via_bot(
        self,
        project: str,
        project_settings: JsonEntry,
        prefs: JsonEntry,
        text: str,
        now: float,
        components: list[JsonEntry] | None = None,
    ) -> SendResult | None:
        """Private message through the project's bot for a linked account, with its buttons.

        This PC hosts the bot: send now. Another PC hosts it and is online: leave the DM in the shared queue (the
        host sends it). Bot offline: None = use the webhook if there is one (no buttons there), else retry later.
        Not linked or no bot: None.
        """
        if not project_settings.get("discord_bot") or not settings.is_linked(prefs):
            return None
        token = self.bots.hosted_token(project)
        if token:
            return send_dm(token, prefs["discord_id"], text, components)
        if self.store.bot_alive(project, now):
            item: JsonEntry = {
                "id": queue_rules.new_id(),
                "discord_id": prefs["discord_id"],
                "text": text,
                "created": now,
            }
            if components:
                item["components"] = components
            ok = self.store.bot_queue_add(project, self.current_user() or "", item, now)
            return SendResult(ok, 200 if ok else 0)
        if project_settings.get("discord_webhook"):
            return None
        return SendResult(False, 0)

    # ── worker ────────────────────────────────────────────────────────────────

    def kick(self) -> None:
        """Start the worker if it is not running (no-op when FLUX_NOTIFY=0)."""
        if not notify_enabled():
            return
        with _worker_lock:
            current = _worker["thread"]
            if current is not None and current.is_alive():
                return
            thread = threading.Thread(target=self._run, name="flux-notify", daemon=True)
            _worker["thread"] = thread
            thread.start()

    def _run(self) -> None:
        while True:
            try:
                self.flush()
                wake = queue_rules.next_wake(self.outbox.load(), time.time())
            except Exception as exc:  # noqa: BLE001 - thread boundary: the worker never dies on one bad pass
                log.warning("notify worker: %s", exc)
                wake = IDLE_POLL_S
            if wake is None:
                with _worker_lock:
                    if not self.outbox.load():
                        _worker["thread"] = None
                        return
                continue
            time.sleep(min(max(wake, 1.0), IDLE_POLL_S))


# Process-wide: one worker thread, and the webhooks that asked to wait (webhook -> time before which nothing is sent).
_worker: dict[str, threading.Thread | None] = {"thread": None}
_worker_lock = threading.Lock()
_webhook_cooldown: dict[str, float] = {}

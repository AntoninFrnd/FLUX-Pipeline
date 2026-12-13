# dispatch.py - queue events for their recipients, then group and send them.
#
# enqueue(event): one queue item per recipient (aliases resolved, author dropped).
# mention / task / retake are due now, publish / calendar after the project's digest delay.
# flush(): every ready item of one person goes out as ONE message on that person's
# channel. A worker thread (started on demand, ends when the queue is empty) calls it.
# Nothing here ever raises into the action of the artist (ADR 0062).
# Channel (ADR 0091): the project's bot DM for a linked account, the webhook as fallback
# while the bot is offline (ADR 0073).

from __future__ import annotations

import os
import threading
import time

from core.logger import get_logger
from features.accounts.api import load_aliases, resolve_user, same_user
from features.notify import outbox, store
from features.notify.channels import discord
from features.notify.events import IMMEDIATE, format_digest

log = get_logger(__name__)

ENV = "FLUX_NOTIFY"
_FALSE = {"0", "false", "no", "off"}
IDLE_POLL_S = 60.0

_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_discord_cooldown: dict[str, float] = {}     # webhook -> time before which nothing is sent


def enabled() -> bool:
    """False when FLUX_NOTIFY is falsey (rollback switch, read at each call)."""
    return os.environ.get(ENV, "1").strip().lower() not in _FALSE


# ── enqueue ───────────────────────────────────────────────────────────────────

def recipients_of(event: dict, aliases: dict[str, str] | None = None) -> list[str]:
    table = load_aliases() if aliases is None else aliases
    out: list[str] = []
    for name in event.get("recipients") or []:
        who = str(resolve_user(str(name).strip(), table) or "").upper()
        if who and not same_user(who, event.get("author", ""), table) and who not in out:
            out.append(who)
    return out


def enqueue(event: dict, *, now: float | None = None, start_worker: bool = True) -> int:
    """Queue *event* for each recipient. Returns the number of items queued; 0 on any error."""
    if not enabled():
        return 0
    try:
        t = outbox.now() if now is None else now
        delay = 0.0
        if event.get("type") not in IMMEDIATE:
            delay = store.read_project(event.get("project", "")).get("digest_minutes", 5) * 60.0
        # Per type opt-out (ADR 0091): a muted type is never queued for that person.
        who_wants = [w for w in recipients_of(event) if store.wants(store.read_user(w), event.get("type", ""))]
        items = [outbox.new_item(event, who, now=t, delay_s=delay) for who in who_wants]
        if items and outbox.add(items):
            if start_worker:
                kick()
            return len(items)
    except Exception as exc:  # noqa: BLE001 - never fails the action that emitted the event
        log.warning("notify %s not queued: %s", event.get("type"), exc)
    return 0


# ── flush ─────────────────────────────────────────────────────────────────────

def _via_bot(project: str, cfg: dict, prefs: dict, text: str, now: float, components: list | None = None):
    """Private message through the project's bot (ADR 0073) for a linked account, with the
    action buttons of *components* (ADR 0091, dm_actions).

    This PC hosts the bot: send now. Another PC hosts it and is online: leave the DM in
    the shared queue (the host sends it). Bot offline: None = use the webhook if there is
    one (no buttons there), else retry later. Not linked or no bot: None.
    """
    if not cfg.get("discord_bot") or not store.is_linked(prefs):
        return None
    from features.notify import discord_bot
    from features.notify.channels import SendResult
    token = discord_bot.hosted_token(project)
    if token:
        return discord_bot.send_dm(token, prefs["discord_id"], text, components)
    if store.bot_alive(project, now):
        from core import config
        item = {"id": outbox.new_item({}, "", now=now)["id"], "discord_id": prefs["discord_id"],
                "text": text, "created": now}
        if components:
            item["components"] = components
        ok = store.bot_queue_add(project, config.get_current_user() or "", item, now)
        return SendResult(ok, 200 if ok else 0)
    if cfg.get("discord_webhook"):
        return None
    return SendResult(False, 0)


def _send_group(project: str, who: str, items: list[dict], now: float) -> str:
    """Send one person's ready items. Returns sent | held | retry | dropped | no_channel."""
    cfg = store.read_project(project)
    prefs = store.read_user(who)
    if not store.has_channel(prefs, cfg):
        return "no_channel"
    events = sorted((i["event"] for i in items), key=lambda e: e.get("at", 0))
    text = format_digest(events, cfg.get("include_project", False),
                         include_text=cfg.get("include_text", True))
    channel = "discord"
    components = []
    if cfg.get("discord_bot") and store.is_linked(prefs):
        from features.notify import dm_actions
        components = dm_actions.components_for(events, who)
    result = _via_bot(project, cfg, prefs, text, now, components)
    if result is not None:
        channel = "discord bot"
    else:
        hook = cfg["discord_webhook"]
        if _discord_cooldown.get(hook, 0.0) > now:
            for i in items:
                i["next_try"] = _discord_cooldown[hook]
            return "held"
        result = discord.send(hook, text, [prefs["discord_id"]])
        if result.retry_after:
            _discord_cooldown[hook] = now + result.retry_after
    types = ",".join(sorted({e.get("type", "?") for e in events}))
    if result.ok:
        log.info("notify %s via %s: sent (%d)", types, channel, len(items))
        return "sent"
    if result.permanent:
        log.warning("notify %s via %s: dropped, HTTP %s", types, channel, result.status)
        return "dropped"
    for i in items:
        outbox.backoff(i, now, result.retry_after)
    log.info("notify %s via %s: retry later, HTTP %s", types, channel, result.status)
    return "retry"


def flush(now: float | None = None) -> dict:
    """Send what is ready. Returns counts per outcome (for tests and the status route)."""
    t = outbox.now() if now is None else now
    stats = {"sent": 0, "held": 0, "retry": 0, "dropped": 0, "no_channel": 0, "expired": 0, "waiting": 0}
    with outbox._lock:
        items, stats["expired"] = outbox.expire(outbox.load(), t)
        groups: dict[tuple[str, str], list[dict]] = {}
        for item in items:
            if outbox.ready(item, t):
                groups.setdefault((item.get("project", ""), item["recipient"]), []).append(item)
            else:
                stats["waiting"] += 1
        done: set[str] = set()
        for (project, who), group in groups.items():
            try:
                outcome = _send_group(project, who, group, t)
            except Exception as exc:  # noqa: BLE001
                log.warning("notify flush error: %s", exc)
                for i in group:
                    outbox.backoff(i, t)
                outcome = "retry"
            stats[outcome] += len(group)
            if outcome in ("sent", "dropped", "no_channel"):
                done.update(i["id"] for i in group)
        outbox.save([i for i in items if i["id"] not in done])
    return stats


def send_test(project: str, who: str) -> dict:
    """Send a test message to *who* now (Parametres > User). Bypasses the queue."""
    cfg = store.read_project(project) if project else dict(store.PROJECT_DEFAULTS)
    prefs = store.read_user(who)
    if not store.has_channel(prefs, cfg):
        return {"ok": False, "reason": "no_channel"}
    text = "Test FLUX : les notifications arrivent ici."
    result = _via_bot(project, cfg, prefs, text, time.time()) if project else None
    if result is None:
        result = discord.send(cfg["discord_webhook"], text, [prefs["discord_id"]])
    log.info("notify test via %s: %s", prefs["channel"], "sent" if result.ok else f"HTTP {result.status}")
    return {"ok": result.ok, "status": result.status, "channel": prefs["channel"]}


# ── worker ────────────────────────────────────────────────────────────────────

def _run() -> None:
    global _worker
    while True:
        try:
            flush()
            wake = outbox.next_wake(outbox.load(), outbox.now())
        except Exception as exc:  # noqa: BLE001
            log.warning("notify worker: %s", exc)
            wake = IDLE_POLL_S
        if wake is None:
            with _worker_lock:
                if not outbox.load():
                    _worker = None
                    return
            continue
        time.sleep(min(max(wake, 1.0), IDLE_POLL_S))


def kick() -> None:
    """Start the worker if it is not running (no-op when FLUX_NOTIFY=0)."""
    global _worker
    if not enabled():
        return
    with _worker_lock:
        if _worker is not None and _worker.is_alive():
            return
        _worker = threading.Thread(target=_run, name="flux-notify", daemon=True)
        _worker.start()

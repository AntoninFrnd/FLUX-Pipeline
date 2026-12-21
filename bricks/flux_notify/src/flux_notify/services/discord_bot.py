"""The Discord bot of a project (ADR 0073): REST calls, the Gateway session, and the bots this PC runs.

Hosted by ONE PC at a time among those that hold the token: they elect the host through a lock on the share and
another one takes over when it leaves (ADR 0082). FLUX opens an outgoing Gateway WebSocket, nothing listens:
    - slash commands /link, /mentions, /calendar, answered ephemerally (BotDesk.answer);
    - private messages for the notifications of linked accounts, with action buttons (ADR 0091, BotDesk.click);
    - DMs left by the other PCs in the share are sent from here (pump).
No intent is requested (0): slash commands and button clicks reach a bot without any. Never DIRECT_MESSAGES: no DM
is read. REST in urllib (relay_http), Gateway with websockets (BSD-3).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from flux_runtime.host_lock import HostLock
from flux_runtime.json_files import JsonEntry
from flux_runtime.logs import get_logger

from flux_notify.core import bot_texts
from flux_notify.core.json_shapes import entry, rows
from flux_notify.infrastructure.machine_files import SentIds
from flux_notify.infrastructure.relay_http import SendResult, classify, request_json
from flux_notify.services.settings_store import BOT_QUEUE_TTL_S, NotifyStore

log = get_logger(__name__)

API = "https://discord.com/api/v10"
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
NOTIFY_ENV = "FLUX_NOTIFY"
BOT_ENV = "FLUX_DISCORD_BOT"
EPHEMERAL = 64
PUMP_S = 5.0
ALIVE_S = 30.0
BEAT_S = 20.0  # flux_runtime.host_lock beat of the project lock (ADR 0082)
CANDIDATE_EVERY_S = 300.0  # a waiting PC says it is ready (the store keeps it 10 min)
_FALSE = {"0", "false", "no", "off"}


def notify_enabled() -> bool:
    """False when FLUX_NOTIFY is falsey (rollback switch, read at each call)."""
    return os.environ.get(NOTIFY_ENV, "1").strip().lower() not in _FALSE


def bot_enabled() -> bool:
    """False when FLUX_NOTIFY or FLUX_DISCORD_BOT is falsey."""
    return notify_enabled() and os.environ.get(BOT_ENV, "1").strip().lower() not in _FALSE


def host_name() -> str:
    """This PC and Windows account, as the other PCs see the host."""
    return f"{socket.gethostname()} ({os.environ.get('USERNAME', '?')})"


# ── REST ──────────────────────────────────────────────────────────────────────


def check_token(token: str) -> dict[str, str]:
    """{"app_id", "name"} of the bot. Raises ValueError (bad token, no network)."""
    status, _, body = request_json("GET", f"{API}/applications/@me", headers=_auth(token))
    if status == 401:
        raise ValueError("Jeton refuse par Discord : recopie-le (onglet Bot > Reset Token)")
    if status != 200:
        raise ValueError(f"Discord ne repond pas (HTTP {status}) : reessaie")
    data: Any = json.loads(body or b"{}")
    bot = entry(data.get("bot"))
    return {"app_id": str(data.get("id") or ""), "name": str(bot.get("username") or data.get("name") or "")}


def register_commands(token: str, app_id: str) -> bool:
    """Declare /link, /mentions and /calendar."""
    status, _, _ = request_json(
        "PUT", f"{API}/applications/{app_id}/commands", bot_texts.COMMANDS, headers=_auth(token)
    )
    return 200 <= status < 300


# Discord DM channel of each recipient, per process.
_dm_channels: dict[str, str] = {}


def send_dm(token: str, discord_id: str, text: str, components: Sequence[JsonEntry] | None = None) -> SendResult:
    """One private message, with the action rows of *components* (ADR 0091). Never raises."""
    if not token or not str(discord_id).isdigit():
        return SendResult(False, 0, 0.0, permanent=True)
    channel = _dm_channels.get(discord_id)
    if not channel:
        status, headers, body = request_json(
            "POST", f"{API}/users/@me/channels", {"recipient_id": discord_id}, headers=_auth(token)
        )
        if status != 200:
            return classify(status, headers, body)
        reply: Any = json.loads(body or b"{}")
        channel = str(reply.get("id") or "")
        _dm_channels[discord_id] = channel
    payload: JsonEntry = {"content": bot_texts.clip_message(text), "allowed_mentions": {"parse": []}}
    if components:
        payload["components"] = list(components)
    status, headers, body = request_json("POST", f"{API}/channels/{channel}/messages", payload, headers=_auth(token))
    if status == 404:
        _dm_channels.pop(discord_id, None)
    return classify(status, headers, body)


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bot {token}"}


# ── what the bot answers ──────────────────────────────────────────────────────


class BotDesk(Protocol):
    """The answers of the bot: slash commands and DM button clicks."""

    def answer(self, project: str, command: str, discord_id: str, now: float, discord_name: str) -> str:
        """The text of a slash command answer."""
        ...

    def click(self, project: str, discord_id: str, custom_id: str, values: list[str]) -> tuple[str, bool]:
        """Apply a DM button click: (answer, done)."""
        ...


def pump(store: NotifyStore, project: str, token: str, sent: SentIds, now: float) -> int:
    """Send the DMs the other PCs left for this host and not sent yet. Returns how many went out."""
    count = 0
    for item in store.bot_queue_items(project, now):
        if item["id"] in sent.ids:
            continue
        components = item.get("components") if isinstance(item.get("components"), list) else None
        result = send_dm(token, str(item.get("discord_id") or ""), str(item.get("text") or ""), components)
        if result.ok or result.permanent:
            sent.ids[item["id"]] = now
            count += result.ok
        if result.retry_after:
            break
    if count:
        sent.save(now)
    return count


# ── Gateway ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BotContext:
    """What a running bot reads and answers with; its ports are read at each use."""

    store: NotifyStore
    desk: BotDesk
    sent_ids: Callable[[str], SentIds]


class BotRunner:
    """One project's bot on this PC: a daemon thread with its own asyncio loop."""

    beat_s = BEAT_S

    def __init__(self, project: str, token: str, context: BotContext, lock: HostLock | None = None) -> None:
        self.project = project
        self.token = token
        self.context = context
        self.lock = lock  # the project's host election lock, made in _life (tests inject one)
        self.app_id = ""
        self.online = False
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._main, name=f"flux-discord-bot-{project}", daemon=True)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ws: Any = None

    def start(self) -> None:
        """Start the bot thread."""
        self.thread.start()

    def stop(self) -> None:
        """Ask the bot to stop and close the Gateway now.

        The loop would only see the flag at the next message (up to a heartbeat, ~40 s), and a handover to another
        process (ADR 0076) must not leave two connections on one token.
        """
        self._stop.set()
        loop, ws = self._loop, self._ws
        if loop and ws and not loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(ws.close(), loop)
            except RuntimeError:
                log.debug("discord bot %s: loop already closed", self.project)

    def _main(self) -> None:
        try:
            asyncio.run(self._life())
        except Exception as exc:  # noqa: BLE001 - thread boundary: a bot error never reaches FLUX
            log.warning("discord bot %s: %s", self.project, type(exc).__name__)
        finally:
            self.online = False

    # ADR 0082: every PC with the token runs this loop; only the holder of the project lock opens the Gateway. The
    # others wait, ready to take over; the one that took it keeps it (no way back to a preferred PC).
    async def _life(self) -> None:
        store = self.context.store
        self._loop = asyncio.get_running_loop()
        if self.lock is None:
            self.lock = HostLock(store.bot_host_lock_path(self.project), host=host_name())
        lock = self.lock
        gateway: asyncio.Task[None] | None = None
        last_seen = 0.0
        try:
            while not self._stop.is_set():
                await lock.tick()
                if lock.holder:
                    if gateway is None or gateway.done():
                        log.info("discord bot %s: this PC hosts it", self.project)
                        gateway = asyncio.create_task(self._gateway())
                else:
                    if gateway is not None:
                        log.info("discord bot %s: hosted elsewhere now, disconnecting", self.project)
                        await self._drop(gateway)
                        gateway = None
                    now = time.time()
                    if now - last_seen >= CANDIDATE_EVERY_S:
                        if not await asyncio.to_thread(self._still_configured):
                            log.info("discord bot %s removed from the project: stopping", self.project)
                            self._stop.set()
                            break
                        await asyncio.to_thread(store.write_candidate, self.project, lock.host, now)
                        last_seen = now
                await self._wait(self.beat_s)
        finally:
            if gateway is not None:
                await self._drop(gateway)
            await asyncio.to_thread(lock.release)

    def _still_configured(self) -> bool:
        try:
            return bool(self.context.store.read_project(self.project).get("discord_bot"))
        except Exception:  # noqa: BLE001 - share unreachable, whatever the error: keep waiting
            return True

    async def _wait(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not self._stop.is_set() and time.monotonic() < end:
            await asyncio.sleep(min(0.5, max(0.0, end - time.monotonic())))

    async def _drop(self, gateway: asyncio.Task[None]) -> None:
        """Close the Gateway at once: two connections on one token are never wanted."""
        ws = self._ws
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001 - closing a dead socket, nothing to report
                log.debug("discord bot %s: socket already closed", self.project)
        gateway.cancel()
        try:
            await gateway
        except (asyncio.CancelledError, Exception):  # noqa: BLE001 - the task ends here whatever it raised
            log.debug("discord bot %s: gateway task ended", self.project)
        self.online, self._ws = False, None

    async def _gateway(self) -> None:
        backoff = 5.0
        while not self._stop.is_set():
            started = time.time()
            try:
                await self._session()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - network boundary: a bot error never reaches FLUX
                log.warning("discord bot %s: %s", self.project, type(exc).__name__)
            self.online, self._ws = False, None
            if self._stop.is_set():
                return
            backoff = 5.0 if time.time() - started > 300 else min(backoff * 2, 300.0)
            await self._wait(backoff)

    async def _session(self) -> None:
        # websockets is only needed by the PC that hosts a bot.
        from websockets.asyncio.client import connect  # noqa: PLC0415 - optional, loaded by the host only

        async with connect(GATEWAY, max_size=2**22) as ws:
            self._ws = ws
            hello: Any = json.loads(await ws.recv())
            interval = float(entry(hello.get("d")).get("heartbeat_interval", 41250)) / 1000.0
            identify = {
                "token": self.token,
                "intents": 0,
                "properties": {"os": "windows", "browser": "flux", "device": "flux"},
            }
            await ws.send(json.dumps({"op": 2, "d": identify}))
            state: JsonEntry = {"seq": None}
            tasks = [asyncio.create_task(self._heartbeat(ws, interval, state)), asyncio.create_task(self._chores())]
            try:
                async for raw in ws:
                    if self._stop.is_set():
                        break
                    message: Any = json.loads(raw)
                    if message.get("s") is not None:
                        state["seq"] = message["s"]
                    op = message.get("op")
                    if op == 1:
                        await ws.send(json.dumps({"op": 1, "d": state["seq"]}))
                    elif op in (7, 9):  # reconnect / invalid session: start over
                        break
                    elif op == 0:
                        await self._dispatch(message.get("t"), entry(message.get("d")))
            finally:
                for task in tasks:
                    task.cancel()

    async def _heartbeat(self, ws: Any, interval: float, state: JsonEntry) -> None:  # noqa: ANN401 - websockets
        await asyncio.sleep(interval * 0.5)
        while True:
            await ws.send(json.dumps({"op": 1, "d": state["seq"]}))
            await asyncio.sleep(interval)

    async def _chores(self) -> None:
        """Heartbeat file for the other PCs, queued DMs, used link codes."""
        store = self.context.store
        sent = self.context.sent_ids(self.project)
        last_alive = 0.0
        while True:
            now = time.time()
            if self.online and now - last_alive >= ALIVE_S:
                current = await asyncio.to_thread(store.read_project, self.project)
                if not current.get("discord_bot"):  # removed from another PC
                    log.info("discord bot %s removed from the project: stopping", self.project)
                    self.stop()
                    return
                await asyncio.to_thread(store.write_alive, self.project, host_name(), now)
                linked = {discord_id for _, discord_id in store.list_linked()}
                await asyncio.to_thread(store.drop_link_codes, self.project, linked, now)
                last_alive = now
            if self.online:
                await asyncio.to_thread(pump, store, self.project, self.token, sent, now)
            await asyncio.sleep(PUMP_S)

    async def _dispatch(self, kind: str | None, data: JsonEntry) -> None:
        if kind == "READY":
            self.app_id = str(entry(data.get("application")).get("id") or "")
            ok = await asyncio.to_thread(register_commands, self.token, self.app_id)
            self.online = True
            log.info("discord bot %s online (commands %s)", self.project, "ok" if ok else "not registered")
        elif kind == "INTERACTION_CREATE" and data.get("type") == 2:
            _keep(asyncio.create_task(self._interaction(data)))
        elif kind == "INTERACTION_CREATE" and data.get("type") == 3:  # a DM button / menu (ADR 0091)
            _keep(asyncio.create_task(self._component(data)))

    async def _interaction(self, data: JsonEntry) -> None:
        interaction_id, interaction_token = data.get("id"), data.get("token")
        user = entry(entry(data.get("member")).get("user") or data.get("user"))
        command = str(entry(data.get("data")).get("name", ""))
        # Defer at once (3 s limit, the shared folder can be slow), then edit the answer.
        await asyncio.to_thread(
            request_json,
            "POST",
            f"{API}/interactions/{interaction_id}/{interaction_token}/callback",
            {"type": 5, "data": {"flags": EPHEMERAL}},
        )
        # The display name is kept with the code, so FLUX shows which Discord account is linked.
        discord_name = str(user.get("global_name") or user.get("username") or "")
        try:
            text = await asyncio.to_thread(
                self.context.desk.answer, self.project, command, str(user.get("id") or ""), time.time(), discord_name
            )
        except Exception as exc:  # noqa: BLE001 - an answer error becomes a polite reply
            log.warning("discord bot /%s failed: %s", command, exc)
            text = "FLUX n'a pas pu repondre, reessaie."
        await asyncio.to_thread(
            request_json,
            "PATCH",
            f"{API}/webhooks/{self.app_id}/{interaction_token}/messages/@original",
            {"content": text, "allowed_mentions": {"parse": []}},
        )
        log.info("discord bot /%s answered", command)

    async def _component(self, data: JsonEntry) -> None:
        """A click under a DM (ADR 0091).

        Acknowledge at once (3 s limit), write the change as the linked FLUX account, then show the result in the DM
        (buttons gone) or, when refused, answer in a message only the clicker sees (buttons kept).
        """
        interaction_id, interaction_token = data.get("id"), data.get("token")
        user = entry(entry(data.get("member")).get("user") or data.get("user"))
        info = entry(data.get("data"))
        await asyncio.to_thread(
            request_json, "POST", f"{API}/interactions/{interaction_id}/{interaction_token}/callback", {"type": 6}
        )
        try:
            text, done = await asyncio.to_thread(
                self.context.desk.click,
                self.project,
                str(user.get("id") or ""),
                str(info.get("custom_id") or ""),
                [str(value) for value in rows(info.get("values"))],
            )
        except Exception as exc:  # noqa: BLE001 - a click error becomes a polite reply
            log.warning("discord bot button failed: %s", exc)
            text, done = "FLUX n'a pas pu enregistrer, reessaie.", False
        if done:
            original = str(entry(data.get("message")).get("content") or "")
            await asyncio.to_thread(
                request_json,
                "PATCH",
                f"{API}/webhooks/{self.app_id}/{interaction_token}/messages/@original",
                {"content": bot_texts.with_result(original, text), "components": [], "allowed_mentions": {"parse": []}},
            )
        else:
            await asyncio.to_thread(
                request_json,
                "POST",
                f"{API}/webhooks/{self.app_id}/{interaction_token}",
                {"content": text, "flags": EPHEMERAL, "allowed_mentions": {"parse": []}},
            )
        log.info("discord bot button answered (%s)", "done" if done else "refused")


# Running interaction tasks: asyncio only keeps a weak reference to a task.
_tasks: set[asyncio.Task[None]] = set()


def _keep(task: asyncio.Task[None]) -> None:
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ── the bots of this PC ───────────────────────────────────────────────────────


class BotRegistry:
    """The bots running in this process, one per project (process-wide state)."""

    def __init__(self) -> None:
        self.runners: dict[str, BotRunner] = {}
        self.lock = threading.Lock()

    def hosted_token(self, project: str) -> str:
        """The token when THIS PC hosts the bot of *project* right now (to send DMs directly).

        A PC that only waits to take over (ADR 0082) leaves the DM in the shared queue.
        """
        runner = self.runners.get(project)
        return runner.token if runner and runner.online else ""

    def is_host(self, project: str) -> bool:
        """True when this PC holds the host election of *project*."""
        runner = self.runners.get(project)
        return bool(runner and runner.lock is not None and runner.lock.holder)

    def is_running(self, project: str) -> bool:
        """True when the bot of *project* is online from this PC."""
        runner = self.runners.get(project)
        return bool(runner and runner.online)


SENT_KEEP_S = 2 * BOT_QUEUE_TTL_S

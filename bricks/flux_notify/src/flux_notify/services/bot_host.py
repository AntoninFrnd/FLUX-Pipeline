"""Start and stop the bots of this PC, and the headless bot loop (ADR 0076, 0082).

A bot starts when this PC holds its token, the project still declares a bot, and this process holds the local bot
lock (one process per PC runs the bots). The headless process (`--discord-bot`) waits while FLUX runs the bots,
then hosts them; every minute it picks up a token added, changed or removed here, and a share back online.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from flux_runtime.logs import get_logger

from flux_notify.infrastructure.bot_process import ProcessLock
from flux_notify.infrastructure.token_vault import TokenVault
from flux_notify.services.discord_bot import BotContext, BotRegistry, BotRunner, bot_enabled

log = get_logger(__name__)

REFRESH_S = 60.0
JOIN_S = 2.0


class BotHost:
    """The bots of this PC, on one registry."""

    def __init__(
        self,
        registry: BotRegistry,
        vault: TokenVault,
        context: BotContext,
        process_lock: ProcessLock,
        enabled: Callable[[], bool] = bot_enabled,
    ) -> None:
        self.registry = registry
        self.vault = vault
        self.context = context
        self.process_lock = process_lock
        self.enabled = enabled

    def start(self, project: str) -> bool:
        """Start the bot of *project* if this PC holds its token. True when running."""
        if not self.enabled():
            return False
        with self.registry.lock:
            if project in self.registry.runners:
                return True
            token = self.vault.load(project)
            if not token:
                return False
            try:
                if not self.context.store.read_project(project).get("discord_bot"):
                    return False  # the team removed the bot: this PC's token is left unused
            except Exception:  # noqa: BLE001 - project folder unreachable now, whatever the error: next start
                return False
            if not self.process_lock.claim():
                log.info("discord bot %s: hosted by another FLUX process of this PC", project)
                return False
            runner = BotRunner(project, token, self.context)
            self.registry.runners[project] = runner
            runner.start()
            return True

    def stop(self, project: str) -> None:
        """Stop the bot of *project*; the last one stopped releases the local lock."""
        with self.registry.lock:
            runner = self.registry.runners.pop(project, None)
            last = not self.registry.runners
        if runner:
            runner.stop()
        if last:
            self.process_lock.release()

    def start_all(self) -> list[str]:
        """Start every bot whose token is on this PC; returns the running ones."""
        return [project for project in self.vault.projects() if self.start(project)]

    def stop_all(self) -> None:
        """Stop every bot and let each release its project lock.

        Released at once (expires 0): another PC, or the headless process of this one, takes over at its next beat
        instead of after the lock's TTL.
        """
        runners = list(self.registry.runners.values())
        for project in list(self.registry.runners):
            self.stop(project)
        for runner in runners:
            if runner.thread.is_alive() and runner.thread is not threading.current_thread():
                runner.thread.join(timeout=JOIN_S)
        self.process_lock.release()

    def refresh(self) -> list[str]:
        """Drop the bots that stopped or whose token changed or left this PC, then start the missing ones."""
        for project, runner in list(self.registry.runners.items()):
            if not runner.thread.is_alive() or runner.token != self.vault.load(project):
                with self.registry.lock:
                    self.registry.runners.pop(project, None)
                runner.stop()
        return self.start_all()

    def run_headless(self, stop_after: float | None = None) -> int:
        """Body of `--discord-bot`: waits while FLUX runs the bots, then hosts them. Returns the exit code."""
        if not self.enabled():
            log.info("headless discord bot: disabled by env")
            return 0
        log.info("headless discord bot: started")
        started = time.time()
        while stop_after is None or time.time() - started < stop_after:
            if not self.vault.projects():
                log.info("headless discord bot: no token on this PC, exiting")
                break
            if self.process_lock.claim():
                self.refresh()
            time.sleep(REFRESH_S if stop_after is None else min(REFRESH_S, 0.05))
        self.stop_all()
        return 0

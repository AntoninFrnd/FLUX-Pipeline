"""Bot host election (ADR 0082): several PCs hold the token, one hosts the bot, the others wait and take over.

The Gateway session is a stub that stays "online"; the election runs on the real HostLock over a temp share.
"""

from __future__ import annotations

import asyncio
import json
import time
import unittest
from unittest import mock

from fake_ports import StoreCase
from flux_notify.services import discord_bot
from flux_notify.services.discord_bot import BotContext, BotRegistry, BotRunner
from flux_runtime.host_lock import HostLock

WAIT_S = 5.0


async def _no_sleep(_seconds: float) -> None:
    return None


class StubGatewayRunner(BotRunner):
    """A BotRunner whose Gateway session is online until its task is cancelled."""

    beat_s = 0.05

    async def _session(self) -> None:
        self.online = True
        try:
            await asyncio.Event().wait()
        finally:
            self.online = False


def wait_for(condition, timeout: float = WAIT_S) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


class FailoverTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.set_bot("P", {"app_id": "9", "name": "FLUXBOT", "host": "PC_A"}, "LEA")
        self.context = BotContext(store=self.store, desk=None, sent_ids=None)  # type: ignore[arg-type]
        self.lock_path = self.store.bot_host_lock_path("P")

    def runner_on(self, host: str) -> StubGatewayRunner:
        lock = HostLock(self.lock_path, host=host, sleep=_no_sleep, settle=(0.0, 0.0), confirm_s=0.0)
        runner = StubGatewayRunner("P", "TOK", self.context, lock)
        self.addCleanup(self._stop_and_wait, runner)
        return runner

    def _stop_and_wait(self, runner: BotRunner) -> None:
        """BotRunner.stop only asks: the thread still releases the lock and writes. The temp share goes after it."""
        runner.stop()
        if runner.thread.is_alive():
            runner.thread.join(WAIT_S)
        self.assertFalse(runner.thread.is_alive(), "the bot thread outlived stop()")

    def test_one_host_then_the_waiting_pc_takes_over_at_a_clean_stop(self):
        first = self.runner_on("PC_A")
        first.start()
        self.assertTrue(wait_for(lambda: first.online))

        second = self.runner_on("PC_B")
        second.start()
        self.assertTrue(wait_for(lambda: "PC_B" in self.store.bot_candidates("P", time.time())))
        time.sleep(0.3)
        self.assertFalse(second.online)  # never two Gateways on one token
        self.assertFalse(second.lock.holder)

        first.stop()
        first.thread.join(2.0)
        self.assertFalse(first.online)
        self.assertTrue(wait_for(lambda: second.online))  # a clean stop releases the lock at once

    def test_no_way_back_to_the_first_pc(self):
        first = self.runner_on("PC_A")
        first.start()
        self.assertTrue(wait_for(lambda: first.online))
        first.stop()
        first.thread.join(2.0)

        second = self.runner_on("PC_B")
        second.start()
        self.assertTrue(wait_for(lambda: second.online))
        returning = self.runner_on("PC_A")
        returning.start()
        time.sleep(0.4)

        self.assertTrue(second.online)
        self.assertFalse(returning.online)

    def test_a_lost_lock_closes_the_gateway(self):
        runner = self.runner_on("PC_A")
        runner.start()
        self.assertTrue(wait_for(lambda: runner.online))

        # Another backend writes its own valid record, as after a share cut on this PC.
        record = {"host": "PC_Z", "nonce": "z", "expires": time.time() + 60, "beat": 1}
        self.lock_path.write_text(json.dumps(record), encoding="utf-8")

        self.assertTrue(wait_for(lambda: not runner.online))
        self.assertFalse(runner.lock.holder)

    def test_waiting_pc_stops_when_the_bot_is_removed_from_the_project(self):
        host = self.runner_on("PC_A")
        host.start()
        self.assertTrue(wait_for(lambda: host.online))
        waiting = self.runner_on("PC_B")
        waiting.start()
        self.assertTrue(wait_for(lambda: "PC_B" in self.store.bot_candidates("P", time.time())))

        self.store.set_bot("P", None, "LEA")
        with mock.patch.object(discord_bot, "CANDIDATE_EVERY_S", 0.0):
            self.assertTrue(wait_for(lambda: not waiting.thread.is_alive()))


class BotPresenceTests(StoreCase):
    def test_candidates_expire_and_can_be_dropped(self):
        self.store.write_candidate("P", "PC_A", 1000.0)
        self.store.write_candidate("P", "PC_B", 1010.0)
        self.assertEqual(self.store.bot_candidates("P", 1020.0), ["PC_A", "PC_B"])
        self.assertEqual(self.store.bot_candidates("P", 1000.0 + 605.0), ["PC_B"])
        self.store.drop_candidate("P", "PC_B")
        self.assertEqual(self.store.bot_candidates("P", 1020.0), ["PC_A"])

    def test_host_now_comes_from_the_heartbeat_and_goes_stale(self):
        self.assertEqual(self.store.bot_host_now("P", 1000.0), "")
        self.store.write_alive("P", "PC_A (adam)", 1000.0)
        self.assertEqual(self.store.bot_host_now("P", 1001.0), "PC_A (adam)")
        self.assertTrue(self.store.bot_alive("P", 1001.0))
        self.assertEqual(self.store.bot_host_now("P", 1000.0 + 121.0), "")

    def test_hosted_token_only_while_the_bot_is_online_here(self):
        registry = BotRegistry()
        runner = BotRunner("P", "TOK", BotContext(store=self.store, desk=None, sent_ids=None))  # type: ignore[arg-type]
        registry.runners["P"] = runner
        self.assertEqual(registry.hosted_token("P"), "")  # a waiting PC leaves the DM in the shared queue
        self.assertFalse(registry.is_host("P"))
        runner.online = True
        self.assertEqual(registry.hosted_token("P"), "TOK")
        self.assertEqual(registry.hosted_token("OTHER"), "")


if __name__ == "__main__":
    unittest.main()

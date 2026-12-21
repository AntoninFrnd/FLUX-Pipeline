"""One bot host per PC (ADR 0076): FLUX and the headless process share a local lock.

A Startup shortcut starts the headless process at logon.

No real Discord, no real Startup folder, no process started (Popen and PowerShell are patched).
"""

from __future__ import annotations

import json
import os
import time
import unittest
from unittest import mock

from fake_ports import FakeVault, StoreCase
from flux_notify.infrastructure import bot_process
from flux_notify.infrastructure.bot_process import FLAG, SHORTCUT_NAME, ProcessLock, StartupShortcut
from flux_notify.services.bot_host import BotHost
from flux_notify.services.discord_bot import BotContext, BotRegistry, BotRunner


class HostCase(StoreCase):
    """A host whose token vault holds P's token, with P's bot declared in the project."""

    def setUp(self):
        super().setUp()
        self.store.set_bot("P", {"app_id": "9"}, "LEA")
        self.registry = BotRegistry()
        self.context = BotContext(store=self.store, desk=None, sent_ids=None)  # type: ignore[arg-type]
        self.lock_path = self.tmp / "bot.lock"

    def host(self, mode: str, tokens: dict[str, str] | None = None) -> BotHost:
        vault = FakeVault({"P": "tok"} if tokens is None else tokens)
        lock = ProcessLock(self.lock_path, mode)
        return BotHost(self.registry, vault, self.context, lock, enabled=lambda: True)

    def hold_lock_elsewhere(self, mode: str) -> None:
        """A live process other than this one (the test runner's parent) holds the lock."""
        record = {"pid": os.getppid(), "mode": mode, "at": time.time()}
        self.lock_path.write_text(json.dumps(record), encoding="utf-8")


class BotHostTests(HostCase):
    def test_app_does_not_start_a_bot_held_by_another_process(self):
        self.hold_lock_elsewhere("headless")
        with mock.patch.object(BotRunner, "start") as start:
            self.assertFalse(self.host("app").start("P"))
        start.assert_not_called()
        self.assertNotIn("P", self.registry.runners)

    def test_refresh_restarts_a_bot_whose_token_changed(self):
        old = BotRunner("P", "old", self.context)
        self.registry.runners["P"] = old
        host = self.host("app", {"P": "new"})
        with (
            mock.patch.object(old.thread, "is_alive", return_value=True),
            mock.patch.object(BotHost, "start_all", return_value=["P"]) as start_all,
        ):
            self.assertEqual(host.refresh(), ["P"])
        self.assertTrue(old._stop.is_set())
        self.assertNotIn("P", self.registry.runners)
        start_all.assert_called_once()


class HeadlessTests(HostCase):
    def test_waits_while_flux_hosts(self):
        self.hold_lock_elsewhere("app")
        host = self.host("headless")
        with mock.patch.object(BotHost, "refresh") as refresh:
            self.assertEqual(host.run_headless(stop_after=0.15), 0)
        refresh.assert_not_called()

    def test_hosts_when_free_marks_the_lock_headless_and_frees_it_at_the_end(self):
        host = self.host("headless")
        modes: list[str] = []

        def record_lock_mode() -> list[str]:
            modes.append(host.process_lock.holder()["mode"])  # type: ignore[index]
            return []

        with mock.patch.object(BotHost, "refresh", side_effect=record_lock_mode):
            host.run_headless(stop_after=0.15)
        self.assertEqual(set(modes), {"headless"})
        self.assertIsNone(host.process_lock.holder())

    def test_exits_at_once_without_a_token_on_this_pc(self):
        host = self.host("headless", {})
        with mock.patch.object(BotHost, "refresh") as refresh:
            self.assertEqual(host.run_headless(), 0)
        refresh.assert_not_called()

    def test_disabled_by_env_exits_without_hosting(self):
        host = BotHost(
            self.registry,
            FakeVault({"P": "tok"}),
            self.context,
            ProcessLock(self.lock_path, "headless"),
            enabled=lambda: False,
        )
        self.assertEqual(host.run_headless(), 0)
        self.assertIsNone(host.process_lock.holder())


class StartupShortcutTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.command = lambda: ("C:/flux/python.exe", ["main.py", FLAG], "C:/flux")
        self.shortcut = StartupShortcut(self.tmp / "Startup", self.command)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_shortcut_paths_go_through_env_not_the_script(self):
        with mock.patch.object(bot_process, "run_powershell") as powershell:
            path = self.shortcut.install()
        script, env = powershell.call_args.args
        self.assertEqual(path, self.tmp / "Startup" / SHORTCUT_NAME)
        self.assertEqual(env["FLUX_LNK"], str(path))
        self.assertIn(FLAG, env["FLUX_ARGS"])
        self.assertNotIn(str(self.tmp), script)

    def test_enabled_follows_the_shortcut_and_remove_twice_is_fine(self):
        self.assertFalse(self.shortcut.enabled())
        self.shortcut.path.parent.mkdir(parents=True)
        self.shortcut.path.write_bytes(b"x")
        self.assertTrue(self.shortcut.enabled())
        self.shortcut.remove()
        self.shortcut.remove()
        self.assertFalse(self.shortcut.enabled())

    def test_spawn_leaves_the_process_tree(self):
        with mock.patch.object(bot_process.subprocess, "Popen") as popen:
            self.shortcut.spawn()
        command = popen.call_args.args[0]
        self.assertEqual(command[:4], ["cmd", "/c", "start", ""])
        self.assertIn(FLAG, command)


if __name__ == "__main__":
    unittest.main()

"""One bot host per PC (ADR 0076): the local lock, and the headless process only ever stopped when it holds it.

Dave's retake: a stale lock whose PID now belongs to another process (a local render) must never be terminated.
No process is started but a short-lived python, nothing is killed (os.kill patched).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from flux_notify.infrastructure import bot_process
from flux_notify.infrastructure.bot_process import ProcessLock


class ProcessLockTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "discord_bot.lock"
        self.lock = ProcessLock(self.path, "app")

    def write_lock(self, pid, mode="app", at=None):
        data = {"pid": pid, "mode": mode, "at": time.time() if at is None else at}
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def test_claim_then_release(self):
        self.assertTrue(self.lock.claim())
        self.assertEqual(self.lock.holder()["pid"], os.getpid())
        self.assertTrue(self.lock.claim())  # kept
        self.lock.release()
        self.assertIsNone(self.lock.holder())

    def test_live_other_process_wins(self):
        self.write_lock(os.getppid())  # the test runner's parent is alive
        self.assertFalse(self.lock.claim())
        self.lock.release()  # not ours: left alone
        self.assertEqual(self.lock.holder()["pid"], os.getppid())

    def test_dead_process_lock_is_taken_over(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        self.write_lock(dead.pid)
        self.assertIsNone(self.lock.holder())
        self.assertTrue(self.lock.claim())

    def test_bad_lock_file_is_free(self):
        self.path.write_text("{oops", encoding="utf-8")
        self.assertIsNone(self.lock.holder())

    def test_stop_headless_only_kills_the_headless_holder(self):
        self.write_lock(os.getppid(), "app")
        with mock.patch.object(bot_process.os, "kill") as kill:
            self.assertFalse(self.lock.stop_headless())
            self.write_lock(os.getppid(), "headless")
            self.assertTrue(self.lock.stop_headless())
        kill.assert_called_once_with(os.getppid(), 15)
        self.assertFalse(self.path.exists())

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_reused_pid_is_never_terminated(self):
        started = bot_process.pid_started(os.getppid())
        self.assertIsNotNone(started)
        self.write_lock(os.getppid(), "headless", at=started - 60)
        self.assertIsNone(self.lock.holder())
        with mock.patch.object(bot_process.os, "kill") as kill:
            self.assertFalse(self.lock.stop_headless())
        kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()

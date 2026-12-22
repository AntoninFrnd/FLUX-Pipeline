"""The local files are still written when Windows refuses the first rename (another program holds the target).

The token vault is tested with a stand-in for the Windows encryption and a fake value.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_notify.infrastructure import token_vault
from flux_notify.infrastructure.bot_process import ProcessLock
from flux_notify.infrastructure.machine_files import OutboxFile


class ReplaceRetryTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

        real_replace = os.replace
        self.attempts = 0

        def refused_once(source: str | Path, target: str | Path) -> None:
            self.attempts += 1
            if self.attempts == 1:
                raise PermissionError("held by another program")
            real_replace(source, target)

        patcher = mock.patch.object(os, "replace", refused_once)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_bot_lock_is_written(self) -> None:
        lock = ProcessLock(self.folder / "discord_bot.lock", "app")

        self.assertTrue(lock.claim())

        self.assertEqual(self.attempts, 2)
        holder = lock.holder()
        assert holder is not None
        self.assertEqual(holder["pid"], os.getpid())

    def test_send_queue_is_written(self) -> None:
        queue = OutboxFile(self.folder / "notify_queue.jsonl")

        self.assertTrue(queue.save([{"recipient": "someone"}]))

        self.assertEqual(self.attempts, 2)
        self.assertEqual(queue.load(), [{"recipient": "someone"}])

    def test_token_file_is_written(self) -> None:
        vault = token_vault.TokenVault(self.folder / "discord_bot_tokens.json")

        with mock.patch.object(token_vault, "protect", return_value="encrypted"):
            vault.save("demo", "fake")

        self.assertEqual(self.attempts, 2)
        self.assertEqual(vault.projects(), ["demo"])


if __name__ == "__main__":
    unittest.main()

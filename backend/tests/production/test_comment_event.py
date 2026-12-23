"""The Activity event of a comment written in the task panel says when it is a retake."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from routers import production as router


class CommentEvent(unittest.TestCase):
    def _action(self, retake: bool) -> str:
        comment = router.CommentNotify(type="char", name="hero", step="geo", task="main", text="x", retake=retake)
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(router, "_ensure_project"),
            mock.patch.object(router, "get_project_path", return_value=Path(folder)),
            mock.patch.object(router, "log_event") as log_event,
        ):
            asyncio.run(router.notify_comment("proj", comment))
        return log_event.call_args.args[1]

    def test_a_retake_is_named_and_a_note_stays_a_comment(self) -> None:
        self.assertEqual(self._action(retake=True), "retake comment")
        self.assertEqual(self._action(retake=False), "comment")


if __name__ == "__main__":
    unittest.main()

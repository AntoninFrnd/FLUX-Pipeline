"""The Activity event of a comment written in the task panel says when it is a retake, and what was said."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from routers import production as router


class CommentEvent(unittest.TestCase):
    def _event(self, text: str, retake: bool = False) -> tuple[str, str]:
        comment = router.CommentNotify(type="char", name="hero", step="geo", task="main", text=text, retake=retake)
        with (
            tempfile.TemporaryDirectory() as folder,
            mock.patch.object(router, "_ensure_project"),
            mock.patch.object(router, "get_project_path", return_value=Path(folder)),
            mock.patch.object(router, "log_event") as log_event,
        ):
            asyncio.run(router.notify_comment("proj", comment))
        return log_event.call_args.args[1], log_event.call_args.kwargs["text"]

    def test_a_retake_is_named_and_a_note_stays_a_comment(self) -> None:
        self.assertEqual(self._event("bras trop raide", retake=True), ("retake comment", "bras trop raide"))
        self.assertEqual(self._event("ok"), ("comment", "ok"))

    def test_a_long_comment_is_cut_on_one_line(self) -> None:
        _, text = self._event("deux\nlignes " + "mot " * 200)
        self.assertTrue(text.startswith("deux lignes mot"))
        self.assertLessEqual(len(text), router.EXCERPT_MAX)


if __name__ == "__main__":
    unittest.main()

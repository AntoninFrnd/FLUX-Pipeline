"""The answer file of Maya: its log reaches the FLUX console, its errors the artist."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from dcc.maya.maya_answer import MayaAnswer, read_answer


class MayaAnswerTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "answer.json"

    def test_sorts_the_log_and_copies_it_to_the_console(self) -> None:
        logs = [
            {"level": "info", "msg": "started"},
            {"level": "WARNING", "msg": "no particles"},
            {"level": "ERROR", "msg": "disk full"},
            {"level": "CRITICAL", "msg": "stopped"},
        ]
        self.file.write_text(json.dumps({"ok": False, "logs": logs}), encoding="utf-8")

        with self.assertLogs(level="INFO") as console:
            answer = read_answer(self.file)

        self.assertIs(answer.values["ok"], False)
        self.assertEqual(answer.warnings, ["no particles"])
        self.assertEqual(answer.reason, " (disk full | stopped)")
        levels = [record.levelname for record in console.records]
        self.assertEqual(levels, ["INFO", "WARNING", "ERROR", "ERROR"])

    def test_no_file_or_a_broken_one_is_an_empty_answer(self) -> None:
        self.assertEqual(read_answer(self.file), MayaAnswer())
        self.file.write_text("{", encoding="utf-8")
        self.assertEqual(read_answer(self.file), MayaAnswer())
        self.assertEqual(MayaAnswer().reason, "")


if __name__ == "__main__":
    unittest.main()

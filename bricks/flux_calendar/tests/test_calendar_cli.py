"""Command line of the team calendar on one calendar.json: add, list, respond, delete."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from flux_calendar.ui.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.file = str(Path(self._tmp.name) / "calendar.json")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--file", self.file, *args])
        return code, out.getvalue(), err.getvalue()

    def test_proposal_round_trip(self):
        code, out, _ = self.run_cli("add", "adam", "Anim", "2026-10-05", "--owner", "milo")
        self.assertEqual(code, 0)
        item = json.loads(out)
        self.assertEqual(item["status"], "proposed")

        code, _, err = self.run_cli("respond", "adam", item["id"], "accept")
        self.assertEqual(code, 1)
        self.assertIn("Seule la personne", err)

        code, out, _ = self.run_cli("respond", "MILO", item["id"], "accept")
        self.assertEqual((code, json.loads(out)["status"]), (0, "accepted"))

        code, out, _ = self.run_cli("list")
        self.assertEqual([listed["id"] for listed in json.loads(out)], [item["id"]])

        code, _, _ = self.run_cli("delete", "adam", item["id"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.run_cli("list")[1]), [])

    def test_empty_file_lists_nothing(self):
        self.assertEqual(json.loads(self.run_cli("list")[1]), [])


if __name__ == "__main__":
    unittest.main()

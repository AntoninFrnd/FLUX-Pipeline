"""flux-accounts command line on one folder of artists."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from flux_accounts.ui import cli


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        (self.folder / "BOB").mkdir()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--folder", str(self.folder), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_rename_then_resolve_and_list(self):
        self.assertEqual(self.run_cli("rename", "bob", "robert")[0], 0)
        code, out, _ = self.run_cli("resolve", "BOB", "EVA")
        self.assertEqual((code, json.loads(out)), (0, {"BOB": "ROBERT", "EVA": "EVA"}))
        self.assertEqual([profile["id"] for profile in json.loads(self.run_cli("list")[1])], ["ROBERT"])

    def test_password_and_check(self):
        self.assertEqual(self.run_cli("password", "BOB", "abcd")[0], 0)
        self.assertEqual(self.run_cli("check", "BOB", "nope")[0], 1)
        self.assertEqual(self.run_cli("check", "BOB", "abcd")[0], 0)

    def test_refused_change_exits_1(self):
        code, _, err = self.run_cli("rename", "EVA", "X")
        self.assertEqual(code, 1)
        self.assertIn("introuvable", err)
        self.assertEqual(json.loads(self.run_cli("new-id", "Adam", "Colin")[1]), "ADAM_C")


if __name__ == "__main__":
    unittest.main()

"""flux-roles command line on one roles.json file."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from flux_roles.ui import cli


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.file = Path(self._tmp.name) / "roles.json"

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--file", str(self.file), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_init_set_show(self):
        self.assertEqual(self.run_cli("init", "adam")[0], 0)
        self.assertEqual(self.run_cli("set", "ADAM", "eva", "lead")[0], 0)
        code, out, _ = self.run_cli("show", "--as", "EVA", "BOB")
        body = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(body["me"]["role"], "lead")
        self.assertEqual([member["name"] for member in body["members"]], ["ADAM", "EVA"])
        self.assertEqual(body["others"], ["BOB"])
        self.assertEqual(self.run_cli("remove", "ADAM", "EVA")[0], 0)
        self.assertEqual(self.run_cli("remove", "ADAM", "ADAM")[0], 1)

    def test_refused_change_exits_1(self):
        self.run_cli("init", "ADAM")
        code, _, err = self.run_cli("set", "EVA", "BOB", "lead")
        self.assertEqual(code, 1)
        self.assertIn("Role Lead requis", err)

    def test_claim_a_file_without_supervisor(self):
        self.run_cli("init", "")
        code, out, _ = self.run_cli("claim", "milo")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["members"], {"MILO": "supervisor"})


if __name__ == "__main__":
    unittest.main()

"""flux-team command line on one journal folder."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from flux_team.ui import cli


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_write_then_show(self):
        folder = str(self.tmp / "team")
        operations = json.dumps([{"op": "put", "fields": {"kind": "channel", "name": "comp"}}])
        self.assertEqual(self.run_cli("--folder", folder, "write", "ADAM", operations, "--lead")[0], 0)
        code, out, _ = self.run_cli("--folder", folder, "show")
        self.assertEqual(code, 0)
        self.assertEqual([record["name"] for record in json.loads(out)], ["comp"])
        self.assertTrue((self.tmp / "team" / "ADAM.jsonl").is_file())

    def test_refused_change_exits_1(self):
        operations = json.dumps([{"op": "put", "fields": {"kind": "channel", "name": "comp"}}])
        code, _, err = self.run_cli("--folder", str(self.tmp / "team"), "write", "EVA", operations)
        self.assertEqual(code, 1)
        self.assertIn("reserve aux leads", err)

    def test_attach_refuses_a_program(self):
        program = self.tmp / "tool.bat"
        program.write_text("echo", encoding="utf-8")
        code, _, err = self.run_cli("attach", "--into", str(self.tmp / "files"), str(program))
        self.assertEqual(code, 1)
        self.assertIn("type de fichier refuse", err)


if __name__ == "__main__":
    unittest.main()

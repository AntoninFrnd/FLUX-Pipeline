"""flux-system command line on a plain projects folder and a docs folder."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from flux_system.ui import cli


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "projects" / "PROJ").mkdir(parents=True)
        (self.root / "projects" / "PROJ" / "a.exr").write_bytes(b"\0" * 10)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_refresh_then_usage(self):
        projects = str(self.root / "projects")
        self.assertEqual(self.run_cli("disk-refresh", "--projects", projects, "--author", "adam")[0], 0)
        code, out, _ = self.run_cli("disk-usage", "--projects", projects)
        self.assertEqual(code, 0)
        view = json.loads(out)
        self.assertEqual((view["file_count"], view["scanned_by"]), (1, "adam"))

    def test_flows_manual_missing_docs_fails_cleanly(self):
        code, _, err = self.run_cli("flows-manual", "--docs", str(self.root / "nope"), "--manual-dir", str(self.root))
        self.assertEqual(code, 1)
        self.assertTrue(err)


if __name__ == "__main__":
    unittest.main()

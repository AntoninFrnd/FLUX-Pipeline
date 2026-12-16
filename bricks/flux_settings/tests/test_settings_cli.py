"""flux-settings command line on a prefs file and a project folder."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_settings.ui import cli


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        self.prefs = self.folder / "prefs.json"
        environment = mock.patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--prefs", str(self.prefs), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_set_then_list_switches(self):
        self.assertEqual(self.run_cli("set", "publish_max_parallel", "4")[0], 0)
        code, out, _ = self.run_cli("switches")
        state = json.loads(out)["publish_max_parallel"]
        self.assertEqual((code, state["value"], state["saved"], state["source"]), (0, "4", 4, "page"))

    def test_a_refused_value_exits_1(self):
        code, _, err = self.run_cli("set", "publish_max_parallel", "99")
        self.assertEqual(code, 1)
        self.assertIn("entre 1 et 64", err)

    def test_project_read_and_change(self):
        project = self.folder / "PROJ"
        project.mkdir()
        (project / "project.json").write_text(json.dumps({"project_id": "p1", "fps": 24}), encoding="utf-8")
        code, out, _ = self.run_cli("project", str(project), "--change", '{"fps": 25}')
        self.assertEqual((code, json.loads(out)["values"]["fps"]), (0, 25))
        self.assertEqual(self.run_cli("project", str(project), "--change", '{"project_id": "x"}')[0], 1)


if __name__ == "__main__":
    unittest.main()

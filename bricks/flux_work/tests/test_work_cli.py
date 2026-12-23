"""flux-work command line on a plain task folder and project."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_work import WorkRef
from flux_work.infrastructure import work_store
from flux_work.ui import cli


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "PROJ" / "shots" / "seq010" / "work" / "houdini" / "fx"

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_status_and_identify(self):
        reserved = work_store.reserve_version(
            self.folder, WorkRef(project="PROJ", task="fx", seq="seq010"), author="adam"
        )
        Path(reserved["scene"]).write_bytes(b"scene")
        work_store.commit_version(self.folder, "w001")
        code, out, _err = self.run_cli("status", self.folder, "--based-on", "w001")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["latest"], "w001")
        code, out, _err = self.run_cli("identify", reserved["scene"])
        self.assertEqual((code, json.loads(out)["task"]), (0, "fx"))
        code, out, _err = self.run_cli("identify", self.root / "free.hip")
        self.assertEqual(json.loads(out), None)

    def test_autosave_and_backups(self):
        with mock.patch.dict(os.environ, {"FLUX_HOUDINI_AUTOSAVE_MINUTES": "7", "LOCALAPPDATA": str(self.root)}):
            code, out, _err = self.run_cli("autosave")
            self.assertEqual((code, json.loads(out)["minutes"]), (0, 7))
            code, out, _err = self.run_cli("backups", self.root / "PROJ", "PROJ", "--days", "0")
        self.assertEqual((code, json.loads(out)["enabled"]), (0, False))


if __name__ == "__main__":
    unittest.main()

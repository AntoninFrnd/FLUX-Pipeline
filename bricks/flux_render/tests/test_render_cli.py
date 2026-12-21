# flux-render command line: job script from a spec, sequence lookup, environment read, refusals as exit code 1.
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from flux_render.ui.cli import main


def _run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_alf_from_a_spec(self):
        spec = self.tmp / "spec.json"
        spec.write_text(
            json.dumps(
                {
                    "title": "T",
                    "project": "team",
                    "user": "adam",
                    "usd_path": "//srv/a.usda",
                    "output_pattern": "//srv/out/a.$F4.exr",
                    "frame_start": 1,
                    "frame_end": 3,
                }
            ),
            encoding="utf-8",
        )
        code, out, _ = _run("alf", str(spec))
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("##AlfredToDo 3.0"))
        self.assertIn("husk", out)

    def test_refused_spec_is_exit_1(self):
        spec = self.tmp / "spec.json"
        spec.write_text(
            json.dumps(
                {
                    "title": "T",
                    "project": "",
                    "user": "a",
                    "usd_path": "//s/a.usda",
                    "output_pattern": "//s/a.$F4.exr",
                    "frame_start": 1,
                    "frame_end": 1,
                }
            ),
            encoding="utf-8",
        )
        code, _, err = _run("alf", str(spec))
        self.assertEqual(code, 1)
        self.assertIn("Tractor project", err)

    def test_sequence_and_environment(self):
        for frame in (1001, 1002):
            (self.tmp / f"sh.{frame}.exr").write_bytes(b"")
        code, out, _ = _run("sequence", str(self.tmp))
        self.assertEqual((code, json.loads(out)["pattern"]), (0, "sh.$F4.exr"))
        code, out, _ = _run("env", str(self.tmp / "missing.json"))
        self.assertEqual((code, json.loads(out)["farm"]["render_tag"]), (0, "husk"))


if __name__ == "__main__":
    unittest.main()

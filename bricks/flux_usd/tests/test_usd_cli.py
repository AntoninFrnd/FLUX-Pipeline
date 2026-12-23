"""The command line: JSON on the output, and an exit code a script can read."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from flux_usd.ui.cli import main
from usd_scenes import CHARACTER, UsdSceneTestCase


class CliTests(UsdSceneTestCase):
    def run_cli(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = main([str(argument) for argument in arguments])
        return code, json.loads(output.getvalue() or "null")

    def test_inspect_clean_check(self):
        source = self.write(CHARACTER)
        result = self.folder / "rig.usda"
        options = ("--department", "rig", "--name", "jerome", "--fps", 25)

        code, summary = self.run_cli("inspect", source)
        self.assertEqual((code, summary["default_prim"]), (0, "hero"))
        code, report = self.run_cli("clean", source, result, *options)
        self.assertEqual((code, report["moved"]), (0, {"/hero": "/jerome"}))
        self.assertEqual(self.run_cli("check", result, *options), (0, []))

    def test_build_component(self):
        geometry = self.folder / "publish" / "model.usda"
        self.clean(CHARACTER, "model")
        plan = self.write(
            json.dumps({"name": "hero", "file_stem": "hero", "geometry": "publish/model.usda"}), "plan.json"
        )

        code, report = self.run_cli("build-component", plan, self.folder / "component")
        self.assertEqual((code, len(report["files"]), report["findings"]), (0, 2, []))
        geometry.unlink()
        code, report = self.run_cli("build-component", plan, self.folder / "component")
        self.assertEqual((code, report["files"], report["findings"][0]["code"]), (1, [], "unreadable"))
        plan.write_text("[]", encoding="utf-8")
        self.assertEqual(self.run_cli("build-component", plan, self.folder / "component"), (2, None))

    def test_blocking_problem_gives_exit_code_1(self):
        file = self.write(CHARACTER)
        code, findings = self.run_cli("check", file, "--department", "model", "--name", "hero", "--fps", 30)
        self.assertEqual((code, findings[0]["level"], findings[0]["code"]), (1, "blocking", "fps"))

    def test_unreadable_file_gives_exit_code_2(self):
        self.assertEqual(self.run_cli("inspect", self.folder / "absent.usda"), (2, None))


if __name__ == "__main__":
    unittest.main()

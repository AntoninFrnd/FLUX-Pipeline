"""The command line: JSON on the output, and an exit code a script can read."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from flux_usd.ui.cli import main
from usd_scenes import CHARACTER, HEADER, UsdSceneTestCase


class CliTests(UsdSceneTestCase):
    def run_cli(self, *arguments):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = main([str(argument) for argument in arguments])
        return code, json.loads(output.getvalue() or "null")

    def test_inspect_clean_check(self):
        source = self.write(CHARACTER)
        result = self.folder / "rig.usda"
        options = ("--department", "rig", "--prim", "jerome", "--fps", 25)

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
        self.assertEqual((code, len(report["files"]), report["findings"]), (0, 3, []))
        geometry.unlink()
        code, report = self.run_cli("build-component", plan, self.folder / "component")
        self.assertEqual((code, report["files"], report["findings"][0]["code"]), (1, [], "unreadable"))
        plan.write_text("[]", encoding="utf-8")
        self.assertEqual(self.run_cli("build-component", plan, self.folder / "component"), (2, None))

    def test_build_assembly_and_shot(self):
        self.clean(CHARACTER, "model")
        copies = [{"name": "hero01", "asset_type": "char", "file": "publish/model.usda"}]
        decor = {"name": "street", "file_stem": "street", "fps": 25, "copies": copies}
        shot = {"file_stem": "sh0020", "fps": 25, "frame_range": [1, 10], "copies": copies}

        for command, document in (("build-assembly", decor), ("build-shot", shot)):
            with self.subTest(command):
                plan = self.write(json.dumps(document), "plan.json")
                code, report = self.run_cli(command, plan, self.folder / command)
                self.assertEqual((code, len(report["files"]), report["findings"]), (0, 3, []))
                missing = self.write(
                    json.dumps({**document, "copies": [{**copies[0], "file": "no.usda"}]}), "plan.json"
                )
                code, report = self.run_cli(command, missing, self.folder / command)
                self.assertEqual((code, report["files"], report["findings"][0]["code"]), (1, [], "missingFile"))
                self.assertEqual(self.run_cli(command, self.write("{}", "plan.json"), self.folder), (2, None))

    def test_build_render(self):
        camera = HEADER.format(root="cameras") + 'def Xform "cameras" {\ndef Camera "main" {\n}\n}\n'
        self.write(camera, "shot.usda")
        document = {"file_stem": "render", "shot": "shot.usda", "output": "$JOB/sh0020.$F4.exr"}
        for level, expected in (({}, 0), ({"settings": {"camera": "/cameras/gone"}}, 1)):
            plan = self.write(json.dumps({**document, "levels": [level]}), "plan.json")
            code, report = self.run_cli("build-render", plan, self.folder)
            self.assertEqual((code, len(report["files"])), (expected, 1 - expected))
        self.assertEqual(self.run_cli("build-render", self.write("{}", "plan.json"), self.folder), (2, None))

    def test_blocking_problem_gives_exit_code_1(self):
        file = self.write(CHARACTER)
        code, findings = self.run_cli("check", file, "--department", "model", "--prim", "hero", "--fps", 30)
        self.assertEqual((code, findings[0]["level"], findings[0]["code"]), (1, "blocking", "fps"))

    def test_unreadable_file_gives_exit_code_2(self):
        self.assertEqual(self.run_cli("inspect", self.folder / "absent.usda"), (2, None))


if __name__ == "__main__":
    unittest.main()

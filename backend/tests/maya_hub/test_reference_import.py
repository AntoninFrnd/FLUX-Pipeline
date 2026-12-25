# mode=reference makes a real Maya reference, or refuses: never a plain import that answers ok.
# Observed in mayapy 2025 (2026-12-23) with ma, mb, fbx, obj, abc and usda files.

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from dcc.maya import maya_import


class ReferenceImport(unittest.TestCase):
    def setUp(self) -> None:
        self.cmds = mock.Mock()
        self.cmds.file.return_value = ["hero_v001:root"]
        self.cmds.ls.return_value = []
        patcher = mock.patch.object(maya_import, "cmds", self.cmds)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, name: str, mode: str = "reference") -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as folder:
            result = Path(folder) / "result.json"
            maya_import.run_import(f"C:/p/{name}", str(result), mode=mode, tag_json='{"project": "P"}')
            return json.loads(result.read_text(encoding="utf-8"))

    def test_each_format_is_referenced_in_a_namespace(self) -> None:
        types = {"ma": "mayaAscii", "mb": "mayaBinary", "fbx": "FBX", "obj": "OBJ", "abc": "Alembic", "usd": "USD Import"}
        for ext, file_type in types.items():
            answer = self._run(f"hero.v001.{ext}")
            self.assertEqual((answer["ok"], answer["nodes"]), (True, ["hero_v001:root"]), ext)
            asked = self.cmds.file.call_args.kwargs
            self.assertEqual((asked["reference"], asked["type"], asked["namespace"]), (True, file_type, "hero_v001"))
            self.assertNotIn("i", asked)
        self.cmds.addAttr.assert_not_called()

    def test_a_usd_file_is_read_with_its_animation_and_its_materials(self) -> None:
        for mode in ("import", "reference"):
            self._run("hero.usd", mode)
            options = self.cmds.file.call_args.kwargs["options"]
            self.assertIn("readAnimData=1", options, mode)
            self.assertIn("preferredMaterial=standardSurface", options, mode)

    def test_a_namespace_never_starts_with_a_digit(self) -> None:
        self._run("010_hero.ma")
        self.assertEqual(self.cmds.file.call_args.kwargs["namespace"], "_010_hero")

    def test_another_format_is_refused(self) -> None:
        answer = self._run("hero.zprj")
        self.assertFalse(answer["ok"])
        self.assertIn(".zprj", answer["logs"][0]["msg"])
        self.cmds.file.assert_not_called()


if __name__ == "__main__":
    unittest.main()

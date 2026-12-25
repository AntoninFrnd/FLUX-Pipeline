# Native USD export of Maya: maya.cmds is faked. The tests check the settings handed to mayaUSDExport, the checks made
# before writing, and that the selection and the time of the artist are put back. The real export runs in mayapy.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from dcc.maya import maya_usd_native_export as usd_export


class FakeCmds:
    def __init__(self) -> None:
        self.version = "2026"
        self.scene = ["|hero", "|hero|body", "|hero|body|bodyShape"]
        self.deformers: dict[str, str] = {}
        self.skinning_method = 0
        self.selection = ["|artist_work"]
        self.time = 7.0
        self.exports: list[dict[str, Any]] = []
        self.export_error: str | None = None

    def about(self, version: bool = False) -> str:
        return self.version

    def loadPlugin(self, name: str, quiet: bool = False) -> None:
        pass

    def objExists(self, node: str) -> bool:
        return node in self.scene

    def ls(self, items: list[str] | None = None, **flags: Any) -> list[str]:
        if flags.get("selection"):
            return list(self.selection)
        if flags.get("type") == "mesh":
            return [node for node in self.scene if node.endswith("Shape")]
        if flags.get("type") == "geometryFilter":
            return list(items or [])
        return list(self.scene)

    def listHistory(self, mesh: str, pruneDagObjects: bool = False) -> list[str]:  # noqa: N803
        return list(self.deformers)

    def nodeType(self, node: str) -> str:
        return self.deformers[node]

    def getAttr(self, plug: str) -> int:
        return self.skinning_method

    def currentTime(self, value: float | None = None, query: bool = False) -> float:
        if value is not None:
            self.time = value
        return self.time

    def select(self, nodes: list[str] | None = None, replace: bool = False, clear: bool = False) -> None:
        self.selection = [] if clear else list(nodes or [])

    def mayaUSDExport(self, **settings: Any) -> None:
        self.time = 99.0
        if self.export_error:
            raise RuntimeError(self.export_error)
        self.exports.append({**settings, "selected": list(self.selection)})


class MayaUsdNativeExport(unittest.TestCase):
    def setUp(self) -> None:
        self.cmds = FakeCmds()
        patcher = mock.patch.object(usd_export, "cmds", self.cmds)
        patcher.start()
        self.addCleanup(patcher.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = (Path(folder.name) / "hero.usda").as_posix()

    def export(self, department: str, frame_range: tuple[float, float] | None = None) -> usd_export.NativeExport:
        return usd_export.export_department(department, ["|hero"], self.file, frame_range)

    def test_each_department_exports_the_nodes_and_leaves_the_artist_as_before(self) -> None:
        for department in usd_export.DEPARTMENTS:
            result = self.export(department, (1, 10))
            self.assertEqual(result, usd_export.NativeExport(self.file, []))
            self.assertEqual(self.cmds.exports[-1]["selected"], ["|hero"])
            self.assertEqual((self.cmds.selection, self.cmds.time), (["|artist_work"], 7.0))

    def test_only_motions_and_camera_are_animated(self) -> None:
        for department in usd_export.DEPARTMENTS:
            self.export(department, (1, 10))
        animated = ["frameRange" in settings for settings in self.cmds.exports]
        self.assertEqual(animated, [False, False, False, False, True, True, True])

    def test_still_camera_needs_no_range_but_motions_do(self) -> None:
        self.export("camera")
        self.assertNotIn("frameRange", self.cmds.exports[-1])
        for department in ("anim", "cfx"):
            with self.subTest(department), self.assertRaisesRegex(usd_export.NativeUsdError, "frame range"):
                self.export(department)

    def test_refuses_before_writing(self) -> None:
        cases = [
            ([], "nothing to export"),
            (["|ghost"], "not in the scene"),
        ]
        for nodes, reason in cases:
            with self.assertRaisesRegex(usd_export.NativeUsdError, reason):
                usd_export.export_department("model", nodes, self.file)
        self.cmds.scene = ["|hero|a:box", "|hero|b:box"]
        with self.assertRaisesRegex(usd_export.NativeUsdError, "same name"):
            usd_export.export_department("model", ["|hero|a:box"], self.file)
        self.assertEqual(self.cmds.exports, [])

    def test_older_maya_is_refused(self) -> None:
        self.cmds.version = "2025"
        with self.assertRaisesRegex(usd_export.NativeUsdError, "Maya 2026 or newer"):
            self.export("model")

    def test_warns_about_what_usd_cannot_move(self) -> None:
        self.cmds.deformers = {"skin1": "skinCluster", "tweak1": "tweak", "wrap1": "wrap"}
        self.cmds.skinning_method = 2
        warnings = self.export("rig").warnings
        self.assertEqual(len(warnings), 2)
        self.assertIn("weight blended", warnings[0])
        self.assertIn("wrap", warnings[1])
        self.assertEqual(self.export("model").warnings, [])

    def test_failed_export_raises_and_puts_the_artist_back(self) -> None:
        self.cmds.export_error = "Maya command error"
        with self.assertRaisesRegex(usd_export.NativeUsdError, "Script Editor"):
            self.export("model")
        self.assertEqual((self.cmds.selection, self.cmds.time), (["|artist_work"], 7.0))


if __name__ == "__main__":
    unittest.main()

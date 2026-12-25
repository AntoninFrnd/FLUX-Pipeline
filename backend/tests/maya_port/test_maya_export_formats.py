"""Maya export: an FBX over a range is baked, and what a format cannot hold is said. Maya is faked."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dcc.maya import maya_export
from dcc.maya.maya_export_client import ANIM_EXTS


class MayaExportTest(unittest.TestCase):
    def setUp(self):
        self.cmds = mock.MagicMock()
        self.cmds.pluginInfo.return_value = True
        self.mel = mock.MagicMock()
        patches = [
            mock.patch.object(maya_export, "cmds", self.cmds),
            mock.patch.object(maya_export, "_IN_MAYA", True),
            mock.patch.dict(sys.modules, {"maya": mock.MagicMock(mel=self.mel), "maya.mel": self.mel}),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.held: dict[object, list[str]] = {"mesh": ["|hero|body|bodyShape"]}
        self.types = {}
        self.cmds.ls.side_effect = self._ls
        self.cmds.nodeType.side_effect = self._node_type

    def _ls(self, *args, **kwargs):
        if "type" not in kwargs:
            return ["|hero"]
        kinds = kwargs["type"] if isinstance(kwargs["type"], tuple) else (kwargs["type"],)
        return [node for kind in kinds for node in self.held.get(kind, [])]

    def _node_type(self, node, inherited=False):
        if inherited:
            return ["geometryFilter", self.types[node]]
        return self.types[node]

    def _mel_commands(self):
        return [call.args[0] for call in self.mel.eval.call_args_list]

    def _export(self, extension, **kwargs):
        return maya_export.export_selection(self.folder / f"out{extension}", extension, **kwargs)

    def test_a_publish_range_bakes_the_fbx_over_it(self):
        self._export(".fbx", frame_start=10, frame_end=40)

        commands = self._mel_commands()
        self.assertIn("FBXExportBakeComplexAnimation -v true", commands)
        self.assertIn("FBXExportBakeComplexStart -v 10", commands)
        self.assertIn("FBXExportBakeComplexEnd -v 40", commands)
        self.assertIn(".fbx", ANIM_EXTS)

    def test_without_range_the_bake_stays_the_choice_of_the_artist(self):
        self._export(".fbx")

        self.assertIn("FBXExportBakeComplexAnimation -v false", self._mel_commands())
        self.assertFalse([command for command in self._mel_commands() if "SplitAnimationIntoTakes" in command])

    def test_deformers_that_fbx_drops_are_named(self):
        self.types = {"bend1": "nonLinear", "skin1": "skinCluster"}
        self.cmds.listHistory.return_value = ["bend1", "skin1"]

        with self.assertLogs("flux", level="WARNING") as logs:
            self._export(".fbx")

        self.assertIn("bend1 (nonLinear)", logs.output[0])
        self.assertNotIn("skin1", logs.output[0])
        self.assertIn("abc", logs.output[0])

    def test_the_deformers_of_a_nurbs_surface_are_named_too(self):
        self.held = {"nurbsSurface": ["|ball|ballShape"]}
        self.types = {"bend1": "nonLinear"}
        self.cmds.listHistory.return_value = ["bend1"]

        with self.assertLogs("flux", level="WARNING") as logs:
            self._export(".fbx")

        self.assertIn("bend1 (nonLinear)", logs.output[0])

    def test_a_step_that_fbx_cannot_take_is_said(self):
        self.cmds.listHistory.return_value = []

        with self.assertLogs("flux", level="WARNING") as logs:
            self._export(".fbx", frame_start=1, frame_end=10, frame_step=0.5)

        self.assertIn("0.5", logs.output[0])
        self.assertIn("FBXExportBakeComplexStep -v 1", self._mel_commands())

    def test_particles_in_fbx_are_said(self):
        self.held["particle"] = ["|dust|dustShape"]
        self.cmds.listHistory.return_value = []

        with self.assertLogs("flux", level="WARNING") as logs:
            self._export(".fbx")

        self.assertIn("particules", logs.output[0])

    def test_a_fluid_keeps_only_its_surface_even_in_abc(self):
        self.held["fluidShape"] = ["|smoke|smokeShape"]

        with self.assertLogs("flux", level="WARNING") as logs:
            self._export(".abc")

        self.assertIn("fluide", logs.output[0])

    def test_two_copies_of_an_asset_are_refused_without_their_namespaces(self):
        self.cmds.ls.side_effect = lambda *args, **kwargs: [] if "type" in kwargs else ["|a:hero", "|b:hero"]

        for extension, option in ((".usd", "stripNamespaces"), (".abc", "strip_namespaces")):
            with self.subTest(extension), self.assertLogs("flux", level="ERROR") as logs:
                written = self._export(extension, options={option: True})

                self.assertIsNone(written)
                self.assertIn("|a:hero et |b:hero", logs.output[0])

    def test_two_copies_of_an_asset_go_out_with_their_namespaces(self):
        self.cmds.ls.side_effect = lambda *args, **kwargs: [] if "type" in kwargs else ["|a:hero", "|b:hero"]

        self.assertIsNotNone(self._export(".usd"))

    def test_an_obj_without_surface_is_refused(self):
        self.held = {}

        with self.assertLogs("flux", level="ERROR"):
            written = self._export(".obj")

        self.assertIsNone(written)
        self.cmds.file.assert_not_called()


if __name__ == "__main__":
    unittest.main()

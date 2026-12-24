"""FLUX Shot reads the assembled shot in the project: its menus, its range, with FLUX closed."""

from __future__ import annotations

import shutil
import sys
import types
import unittest
from unittest import mock

from dcc.houdini.hda import flux_shot_switch_hda
from tests.houdini_autostart._hda_node import Node, NodeTestCase


class ShotModule(NodeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.shot = self.file("shots/001/0010/usd/shot_001_0010.usda")
        self.file("shots/001/0020/usd/shot_001_0020.usda")
        self.served = self.module(flux_shot_switch_hda.MODULE_FUNCTIONS)
        self.served["flux_set_job"] = lambda path: None
        self.served["shot_timing"] = lambda file: ((1001, 1100), 25.0)            # test_project_reader
        self.applied: list[Node] = []
        self.served["apply_frame_range"] = self.applied.append

        hou = types.SimpleNamespace(hipFile=types.SimpleNamespace(path=lambda: "/p/untitled.hip"))
        self.enterContext(mock.patch.dict(sys.modules, {"hou": hou}))
        self.node = Node(project="proj", seq="001", shot="0010", resolved_path="/p/old.usda",
                         frame_rangex=1, frame_rangey=1, fps=24, follow_range=1, camera_auto=1)

    def test_menus_list_the_assembled_shots(self) -> None:
        self.assertEqual(self.served["menu_seq"](self.node), ["001", "001"])
        self.assertEqual(self.served["menu_shot"](self.node), ["0010", "0010", "0020", "0020"])

    def test_a_project_out_of_reach_keeps_the_stage(self) -> None:
        shutil.rmtree(self.project)
        self.served["resolve_path"](self.node)
        self.assertEqual(self.node.evalParm("resolved_path"), "/p/old.usda")
        self.assertIn("introuvable", self.node.evalParm("status_msg"))

    def test_opening_a_scene_never_moves_the_timeline(self) -> None:
        self.served["on_loaded"](self.node)
        self.assertEqual(self.applied, [])
        self.assertEqual(self.node.values("resolved_path", "frame_rangex", "frame_rangey", "fps"),
                         (self.shot, 1001, 1100, 25.0))

    def test_choosing_a_shot_moves_the_timeline(self) -> None:
        self.served["resolve_path"](self.node)
        self.assertEqual(self.applied, [self.node])
        self.assertIn("images 1001-1100", self.node.evalParm("status_msg"))


if __name__ == "__main__":
    unittest.main()

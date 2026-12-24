# P0 Houdini Work (2026-10-09): a Production edit that regenerates a shot stage is pushed
# to the open Houdini; FLUX Shot Import follows the new range and reloads its layer, the
# timeline only moves when it showed this shot.

from __future__ import annotations

import shutil
import sys
import types
import unittest
from unittest import mock

from dcc.houdini import shot_sync
from dcc.houdini.hda import flux_shot_switch_hda
from tests.houdini_autostart._hda_node import Node, NodeTestCase


def _fake_hou(shown):
    hou = types.ModuleType("hou")
    state = {"range": shown, "frame": None}
    hou.fps = lambda: 24.0
    hou.setFps = lambda v: None
    hou.setFrame = lambda f: state.__setitem__("frame", f)
    hou.playbar = types.SimpleNamespace(
        frameRange=lambda: tuple(float(v) for v in state["range"]),
        setFrameRange=lambda a, b: state.__setitem__("range", (a, b)),
        setPlaybackRange=lambda a, b: None)
    return hou, state


class RefreshFromFlux(NodeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.shot = self.file("shots/010/0020/usd/shot_010_0020.usda")
        self.ns = self.module(flux_shot_switch_hda.MODULE_FUNCTIONS)
        self.ns["shot_timing"] = lambda file: ((1001, 1080), 24.0)
        self.reloaded: list = []
        self.ns["_reload"] = lambda node, inner_nodes: self.reloaded.append(node)
        self.node = Node(project="proj", seq="010", shot="0020", frame_rangex=1001, frame_rangey=1050, fps=24.0,
                         follow_range=1, resolved_path="old", status_msg="")

    def _run(self, shown, changed=(("010", "0020"),), project="proj"):
        hou, state = _fake_hou(shown)
        with mock.patch.dict(sys.modules, {"hou": hou}):
            res = self.ns["refresh_from_flux"](self.node, project, [list(c) for c in changed])
        return res, state

    def test_new_range_layer_reload_and_timeline_that_showed_the_shot(self) -> None:
        res, state = self._run(shown=(1001, 1050))
        self.assertEqual(res, "timeline")
        self.assertEqual((self.node.evalParm("frame_rangex"), self.node.evalParm("frame_rangey")), (1001, 1080))
        self.assertEqual(self.node.evalParm("resolved_path"), self.shot)
        self.assertEqual(self.reloaded, [self.node])
        self.assertEqual(state["range"], (1001, 1080))
        self.assertIn("1001-1080", self.node.evalParm("status_msg"))

    def test_timeline_of_another_shot_is_not_moved(self) -> None:
        res, state = self._run(shown=(1, 240))
        self.assertEqual(res, "updated")
        self.assertEqual(state["range"], (1, 240))
        self.assertEqual(self.node.evalParm("frame_rangey"), 1080)

    def test_other_shot_or_project_is_not_concerned(self) -> None:
        self.assertIsNone(self._run(shown=(1001, 1050), changed=(("010", "0030"),))[0])
        self.assertIsNone(self._run(shown=(1001, 1050), project="other")[0])
        self.assertEqual(self.reloaded, [])

    def test_case_of_the_shot_name_matters(self) -> None:
        # D61: token values keep their case, "SH020" is another shot than "0020".
        self.assertIsNone(self._run(shown=(1, 2), changed=(("SEQ010", "SH020"),))[0])

    def test_a_project_out_of_reach_keeps_the_stage(self) -> None:
        shutil.rmtree(self.project)
        res, _ = self._run(shown=(1001, 1050))
        self.assertEqual(res, "missing")
        self.assertEqual((self.reloaded, self.node.evalParm("resolved_path")), ([], "old"))


class Notifier(unittest.TestCase):
    def test_code_compiles_and_carries_the_shots(self) -> None:
        code = shot_sync.build_refresh_code("proj", [("010", "0020")])
        compile(code, "<refresh>", "exec")
        self.assertIn("[['010', '0020']]", code)
        self.assertIn("refresh_from_flux", code)

    def test_every_connected_houdini_is_asked_and_errors_do_not_stop(self) -> None:
        calls = []

        class _Client:
            def __init__(self, port):
                self.port = port

            def run(self, code, timeout):
                calls.append((self.port, timeout))
                if self.port == 48885:
                    raise OSError("refused")
                return {"ok": True, "result": [["/stage/flux_shot1", "updated"]]}

        out = shot_sync.notify_shot_stages("proj", [("010", "0020")],
                                           ports=lambda: [48884, 48885], client_factory=_Client)
        self.assertEqual([c[0] for c in calls], [48884, 48885])
        self.assertTrue(out[48884]["ok"])
        self.assertFalse(out[48885]["ok"])
        self.assertLessEqual(calls[0][1], 60)

    def test_no_changed_shot_scans_nothing(self) -> None:
        scanned = []
        out = shot_sync.notify_shot_stages("proj", [], ports=lambda: scanned.append(1) or [])
        self.assertEqual((out, scanned), ({}, []))
        self.assertIsNone(shot_sync.notify_shot_stages_async("proj", []))


if __name__ == "__main__":
    unittest.main()

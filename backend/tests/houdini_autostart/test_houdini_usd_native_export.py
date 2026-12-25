"""Native USD export of Houdini: which network each selection builds, and what stays of it. Houdini is faked."""

from __future__ import annotations

import importlib
import sys
import unittest
from unittest import mock

MODULE = "dcc.houdini.houdini_usd_native_export"


class _HouError(Exception):
    def instanceMessage(self):
        return str(self)


def _export_module():
    hou = mock.MagicMock()
    hou.Error = _HouError
    hou.ObjNode = type("ObjNode", (), {})
    hou.fps.return_value = 25.0
    hou.selectedNodes.return_value = []
    patcher = mock.patch.dict(sys.modules, {"hou": hou})
    patcher.start()
    sys.modules.pop(MODULE, None)
    return importlib.import_module(MODULE), hou, patcher


def _node(category, outputs=1):
    node = mock.MagicMock()
    node.type.return_value.category.return_value.name.return_value = category
    node.outputConnectors.return_value = [None] * outputs
    return node


class NativeExportTest(unittest.TestCase):
    def setUp(self):
        self.module, self.hou, patcher = _export_module()
        self.addCleanup(patcher.stop)

        # Every temporary node is kept by type, to read what was built.
        self.created = []
        self.networks = []

        def create_network(node_type, _name):
            network = mock.MagicMock()
            network.createNode.side_effect = self._create
            self.networks.append(network)
            return network

        self.obj = mock.MagicMock()
        self.obj.createNode.side_effect = create_network
        self.scene = {}
        self.hou.node.side_effect = lambda path: self.obj if path == "/obj" else self.scene.get(path)

    def _create(self, node_type):
        node = mock.MagicMock()
        node.type.return_value.name.return_value = node_type
        node.parm.return_value.deleteAllKeyframes = mock.MagicMock()
        parms = {}
        node.parm.side_effect = lambda name: parms.setdefault(name, mock.MagicMock())
        node.parms_set = parms
        node.parent.return_value.createNode.side_effect = self._create
        node.geometry.return_value.findPrimAttrib.return_value = self.path_attribute
        node.geometryAtFrame.side_effect = self.at_frame
        node.errors.return_value = self.rop_errors if node_type == "usd_rop" else ()
        prim = mock.MagicMock()
        prim.GetName.return_value = "asset"
        node.stage.return_value.GetPseudoRoot.return_value.GetChildren.return_value = [prim]
        self.created.append((node_type, node))
        return node

    rop_errors = ()
    path_attribute = None
    at_frame = None

    def _types(self):
        return [node_type for node_type, _ in self.created]

    def _value(self, node_type, parm):
        node = next(node for created, node in self.created if created == node_type)
        return node.parms_set[parm].set.call_args.args[0]

    def test_geometry_goes_through_one_sop_import(self):
        self.scene = {"/obj/a/OUT": _node("Sop"), "/obj/b/OUT": _node("Sop")}

        result = self.module.export_department("model", list(self.scene), "C:/x/model.usd", (1.0, 10.0))

        self.assertEqual(self._types(), ["object_merge", "sopimport", "configurelayer", "usd_rop"])
        self.assertEqual(self._value("usd_rop", "trange"), "off")
        self.assertEqual(self._value("usd_rop", "savestyle"), "flattenalllayers")
        self.assertEqual(result.warnings, [])
        for network in self.networks:
            network.destroy.assert_called_once()

    def _moment(self, points, normals):
        moment = mock.MagicMock()
        moment.pointFloatAttribValuesAsString.return_value = points
        moment.vertexFloatAttribValuesAsString.return_value = normals
        return moment

    def test_normals_left_behind_by_a_moving_cache_are_computed_again(self):
        self.scene = {"/obj/a/OUT": _node("Sop")}
        for normals_at, expected in ((lambda _frame: b"rest", True), (lambda frame: b"%d" % frame, False)):
            self.created.clear()
            self.at_frame = lambda frame, normals_at=normals_at: self._moment(b"%d" % frame, normals_at(frame))
            with self.subTest(recomputed=expected):
                self.module.export_department("cfx", list(self.scene), "C:/x/cfx.usd", (1.0, 10.0))
                self.assertEqual("normal" in self._types(), expected)

    def test_character_animation_reads_the_given_pose_over_the_frame_range(self):
        self.scene = {"/obj/c/char": _node("Sop", outputs=3), "/obj/c/pose": _node("Sop")}

        self.module.export_department("anim", list(self.scene), "C:/x/anim.usd", (1.0, 10.0))

        self.assertEqual(self._types()[:4], ["python", "python", "python", "kinefx::sopcharacterimport"])
        self.assertEqual(self._value("usd_rop", "f2"), 10.0)
        self.assertEqual(self._value("kinefx::sopcharacterimport", "f2"), 10.0)

        # The pose is read again at each frame; the geometry and the capture pose are not.
        reads_the_frame = []
        for node_type, node in self.created:
            if node_type == "python":
                reads_the_frame.append("hou.frame()" in node.parms_set["python"].set.call_args.args[0])
        self.assertEqual(reads_the_frame, [False, False, True])

    def test_a_character_named_by_path_keeps_its_parts(self):
        """The character import only splits the parts on `name`: `path` is copied into it first."""
        self.scene = {"/obj/c/char": _node("Sop", outputs=3)}
        for attribute, scripts in ((mock.MagicMock(), 3), (None, 2)):
            self.created.clear()
            self.path_attribute = attribute
            with self.subTest(has_path=attribute is not None):
                self.module.export_department("rig", list(self.scene), "C:/x/rig.usd")
                self.assertEqual(self._types().count("python"), scripts)

    def test_lop_nodes_are_fetched(self):
        self.scene = {"/stage/a": _node("Lop"), "/stage/b": _node("Lop")}

        with mock.patch.object(self.module, "complete_materials") as complete:
            self.module.export_department("look", list(self.scene), "C:/x/look.usd", meters_per_unit=0.01)
        complete.assert_called_once()

        self.assertEqual(self._value("configurelayer", "metersperunit"), 0.01)
        self.assertEqual(self._types(), ["fetch", "fetch", "merge", "configurelayer", "usd_rop"])

    def test_refused_selections_say_why(self):
        self.scene = {"/obj/a/OUT": _node("Sop"), "/stage/a": _node("Lop")}
        refused = [
            ("model", [], "nothing is selected"),
            ("model", ["/obj/gone"], "does not exist"),
            ("model", ["/obj/a/OUT", "/stage/a"], "only SOP nodes or only LOP nodes"),
            ("look", ["/obj/a/OUT"], "LOP nodes"),
            ("rig", ["/obj/a/OUT"], "KineFX character"),
            ("lighting", ["/obj/a/OUT"], "unknown department"),
        ]
        for department, nodes, reason in refused:
            with self.subTest(reason=reason), self.assertRaisesRegex(self.module.NativeUsdError, reason):
                self.module.export_department(department, nodes, "C:/x/file.usd")

    def test_failed_write_removes_the_temporary_networks_and_restores_the_frame(self):
        self.scene = {"/stage/a": _node("Lop")}
        self.rop_errors = ("disk full",)
        self.hou.frame.return_value = 7.0

        with self.assertRaisesRegex(self.module.NativeUsdError, "disk full"):
            self.module.export_department("model", ["/stage/a"], "C:/x/model.usd")

        for network in self.networks:
            network.destroy.assert_called_once()
        self.hou.setFrame.assert_called_once_with(7.0)


if __name__ == "__main__":
    unittest.main()

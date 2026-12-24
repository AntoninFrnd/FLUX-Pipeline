"""Export of one Houdini node: which ROP each case builds, what is refused and what is said. Houdini is faked."""

from __future__ import annotations

import importlib
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest import mock

MODULE = "dcc.houdini.houdini_node_export"
ROP_PARMS = {"alembic": "filename", "rop_geometry": "sopoutput"}


class _HouError(Exception):
    def instanceMessage(self):
        return str(self)


class _Node(mock.MagicMock):
    """A node with a category and a type; its parameters are kept by name."""


def _node(category, type_name, parent=None, spec=None):
    node = _Node(spec=spec) if spec else _Node()
    node.type.return_value.category.return_value.name.return_value = category
    node.type.return_value.name.return_value = type_name
    node.type.return_value.nameComponents.return_value = ("", "", type_name, "")
    node.path.return_value = f"/obj/{type_name}1"
    node.childTypeCategory.return_value = None
    node.inputs.return_value = []
    node.inputConnections.return_value = []
    node.parent.return_value = parent
    parms = defaultdict(mock.MagicMock)
    node.parm.side_effect = parms.__getitem__
    node.parms_by_name = parms
    node.isTimeDependent.return_value = False
    return node


class NodeExportTest(unittest.TestCase):
    def setUp(self):
        self.hou = mock.MagicMock()
        self.hou.Error = _HouError
        self.hou.ObjNode = type("ObjNode", (), {})
        self.hou.primType.VDB, self.hou.primType.Volume = "VDB", "Volume"
        patcher = mock.patch.dict(sys.modules, {"hou": self.hou})
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop(MODULE, None)
        self.module = importlib.import_module(MODULE)

        self.created = {}
        self.network = self._network("Object", "geo")
        self.roots = {"/out": self._network("Manager", "out"), "/obj": self._network("Manager", "obj")}
        self.hou.node.side_effect = self.roots.get
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def _network(self, category, type_name):
        network = _node(category, type_name)
        network.createNode.side_effect = self._create(network)
        return network

    def _create(self, parent):
        def create(node_type, node_name=None):
            node = _node("Sop", node_type, parent)
            node.createNode.side_effect = self._create(node)
            self.created.setdefault(node_type, []).append(node)
            return node

        return create

    def _sop(self, type_name="box", kinds=("Poly",)):
        sop = _node("Sop", type_name, self.network)
        geometry = sop.geometry.return_value
        geometry.iterPrims.return_value = [mock.MagicMock(**{"type.return_value": kind}) for kind in kinds]
        geometry.iterPoints.return_value = [mock.MagicMock()]
        return sop

    def _export(self, node, extension, frame_range=None):
        self.roots[node.path()] = node
        output = str(self.folder / f"out{extension}")
        # The object holding the SOP: the walk up stops on an ObjNode.
        self.network.__class__ = type("_Object", (_Node, self.hou.ObjNode), {})
        return self.module.export_node(node.path(), extension, output, ROP_PARMS, frame_range)

    def test_a_sop_named_as_a_rop_is_read_like_any_sop(self):
        alembic = self._sop("alembic")

        said = self._export(alembic, ".obj")

        self.assertIsNone(said["rop"])
        self.assertIn("rop_geometry", self.created)

    def test_a_rop_of_the_artist_is_cooked_as_it_is(self):
        rop = _node("Driver", "alembic", self.roots["/out"])

        said = self._export(rop, ".abc")

        self.assertEqual(said["rop"], rop.path())
        self.assertEqual(self.created, {})

    def test_the_transform_of_the_object_is_kept(self):
        for extension in (".fbx", ".obj", ".bgeo.sc", ".usd"):
            self.created.clear()
            self._export(self._sop(), extension)
            self.assertIn("object_merge", self.created, extension)

    def test_alembic_places_the_geometry_by_itself(self):
        self._export(self._sop(), ".abc")

        self.assertNotIn("object_merge", self.created)

    def test_temporary_nodes_are_removed(self):
        self._export(self._sop(), ".obj")

        for nodes in self.created.values():
            for node in nodes:
                node.destroy.assert_called_once_with()

    def test_a_camera_is_written_as_a_camera(self):
        camera = _node("Object", "cam", self.roots["/obj"])

        self._export(camera, ".usd", (1, 24, 1))

        network = self.created["lopnet"][0]
        network.createNode.assert_any_call("sceneimport")

    def test_a_format_without_camera_refuses_it(self):
        camera = _node("Object", "cam", self.roots["/obj"])

        with self.assertRaisesRegex(Exception, "caméra"):
            self._export(camera, ".obj")

    def test_a_character_is_written_with_its_skeleton(self):
        deform = self._sop("bonedeform")
        deform.inputConnections.return_value = [
            mock.MagicMock(**{"inputIndex.return_value": index, "outputIndex.return_value": index})
            for index in range(3)
        ]

        self._export(deform, ".fbx", (1, 24, 1))

        self.assertIn("kinefx::rop_fbxcharacteroutput", self.created)
        self.assertNotIn("rop_fbx", self.created)

    def test_a_deforming_mesh_in_fbx_keeps_its_motion_in_a_vertex_cache(self):
        create = self.network.createNode.side_effect

        def create_moving(node_type, node_name=None):
            node = create(node_type, node_name)
            node.isTimeDependent.return_value = node_type == "object_merge"
            return node

        self.network.createNode.side_effect = create_moving

        self._export(self._sop(), ".fbx", (1, 24, 1))

        self.created["rop_fbx"][0].parms_by_name["deformsasvcs"].set.assert_called_with(True)

    def test_a_failed_cook_names_the_exported_node_and_frame(self):
        self.hou.timeToFrame.side_effect = lambda time: round(time * 24 + 1)
        rop = _node("Driver", "rop_geometry", self.roots["/out"])
        rop.render.side_effect = _HouError(
            "The attempted operation failed.\nError cooking /obj/sim/guidedeform at time -1.958333"
        )

        with self.assertRaisesRegex(RuntimeError, "Export of /obj/rop_geometry1 failed at frame -46") as raised:
            self._export(rop, ".bgeo.sc")

        self.assertIn("Error cooking /obj/sim/guidedeform", str(raised.exception))
        self.assertNotIn("The attempted operation failed", str(raised.exception))

    def test_particles_in_fbx_are_refused(self):
        with self.assertRaisesRegex(Exception, "particules"):
            self._export(self._sop(kinds=()), ".fbx")

    def test_volumes_turned_into_polygons_are_said(self):
        said = self._export(self._sop(kinds=("VDB",)), ".abc")

        self.assertIn("volumes", said["warnings"][0])


if __name__ == "__main__":
    unittest.main()

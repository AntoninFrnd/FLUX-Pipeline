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


def _moved(x):
    """The parts of a world transform, moved along x."""
    return {"translate": (x, 0.0, 0.0), "rotate": (0.0, 0.0, 0.0), "scale": (1.0, 1.0, 1.0)}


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
        self.on_create = {}
        """Per node type, what a test changes on the nodes created."""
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
            node.node_name = node_name
            self.created.setdefault(node_type, []).append(node)
            self.on_create.get(node_type, lambda created: None)(node)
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

    def test_every_format_reads_the_geometry_in_the_world(self):
        for extension in (".abc", ".fbx", ".obj", ".bgeo.sc", ".usd"):
            self.created.clear()
            self._export(self._sop(), extension)

            merge = self.created["object_merge"][0]
            merge.parms_by_name["xformtype"].set.assert_called_once_with("local")
            # Read into a temporary object at the origin: the parents of the object are in the points.
            self.assertIn("subnet", self.created, extension)

    def test_the_fbx_of_a_geo_object_moves_as_it_does_in_the_world(self):
        shown = self._sop()
        self.network.renderNode.return_value = shown
        self.network.childTypeCategory.return_value = mock.MagicMock(**{"name.return_value": "Sop"})
        self.network.worldTransformAtTime.return_value.explode.return_value = _moved(20.0)

        self._export(self.network, ".fbx", (1, 3, 1))

        baked = self.created["geo"][0]
        self.assertEqual(baked.parms_by_name["tx"].setKeyframe.call_count, 3)
        self.assertEqual(self.created["object_merge"][0].parms_by_name["xformtype"].set.call_args.args, ("none",))

    def test_temporary_nodes_are_removed(self):
        self._export(self._sop(), ".obj")

        for nodes in self.created.values():
            for node in nodes:
                node.destroy.assert_called_once_with()

    def _camera(self):
        camera = _node("Object", "cam", self.roots["/obj"])
        camera.worldTransformAtTime.return_value.explode.return_value = _moved(7.0)
        return camera

    def test_a_camera_is_written_as_a_camera_and_no_temporary_rop_is_returned(self):
        said = self._export(self._camera(), ".usd", (1, 24, 1))

        imported = self.created["sceneimport"][0]
        imported.parms_by_name["objdestpath"].set.assert_called_with("/cameras")
        self.assertIsNone(said["rop"])

    def test_a_copernicus_node_is_written_by_an_image_rop_wired_to_it(self):
        image = _node("Cop", "constant", self._network("Object", "copnet"))

        self._export(image, ".exr")

        self.created["rop_image"][0].setFirstInput.assert_called_with(image)

    def test_an_image_in_a_geometry_format_is_refused(self):
        image = _node("Cop", "constant", self._network("Object", "copnet"))

        with self.assertRaisesRegex(Exception, "image"):
            self._export(image, ".abc")

    def test_the_alembic_of_a_camera_is_written_from_the_root_of_obj(self):
        camera = self._camera()

        self._export(camera, ".abc", (1, 24, 1))

        rop = self.created["alembic"][0]
        rop.parms_by_name["root"].set.assert_called_with("/obj")
        rop.parms_by_name["objects"].set.assert_called_with(camera.path())

    def test_the_fbx_of_a_camera_carries_its_parents_on_every_frame(self):
        self._export(self._camera(), ".fbx", (1, 10, 1))

        baked = self.created["cam"][0]
        self.assertEqual(baked.parms_by_name["tx"].setKeyframe.call_count, 10)

    def test_a_format_without_camera_refuses_it(self):
        camera = self._camera()

        with self.assertRaisesRegex(Exception, "caméra"):
            self._export(camera, ".obj")

    def _character(self):
        deform = self._sop("bonedeform")
        deform.inputConnections.return_value = [
            mock.MagicMock(**{"inputIndex.return_value": index, "outputIndex.return_value": index})
            for index in range(3)
        ]
        for connection in deform.inputConnections.return_value:
            connection.inputNode.return_value = self._sop("source")
        return deform

    def test_a_character_is_written_with_its_skeleton_and_a_clip(self):
        self.on_create["object_merge"] = lambda merge: merge.geometry.return_value.configure_mock(
            **{"findGlobalAttrib.return_value": None}
        )

        self._export(self._character(), ".fbx", (1, 24, 1))

        self.assertIn("kinefx::rop_fbxcharacteroutput", self.created)
        self.assertNotIn("rop_fbx", self.created)
        snippet = self.created["attribwrangle"][0].parms_by_name["snippet"].set.call_args.args[0]
        self.assertIn("d@clipinfo", snippet)

    def test_a_character_whose_skin_has_no_name_takes_the_one_of_its_object(self):
        self.on_create["object_merge"] = lambda merge: merge.geometry.return_value.configure_mock(
            **{"findPrimAttrib.return_value": None}
        )

        self._export(self._character(), ".fbx", (1, 24, 1))

        snippets = [
            node.parms_by_name["snippet"].set.call_args.args[0] for node in self.created["attribwrangle"]
        ]
        self.assertIn("s@name", snippets[0])

    def test_a_deforming_mesh_in_fbx_keeps_its_motion_in_a_vertex_cache(self):
        self.on_create["object_merge"] = lambda merge: merge.isTimeDependent.configure_mock(return_value=True)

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

# test_object_import.py - which files become Houdini objects instead of one geometry node (cameras, props, skeletons).

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from dcc.houdini import houdini_import, object_import


class FakeClient:
    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result
        self.codes: list[str] = []

    def run(self, code: str) -> dict[str, Any]:
        compile(code, "<flux_run>", "exec")
        self.codes.append(code)
        return {"ok": True, "result": self.result}


class ObjectImport(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def _file(self, name: str, content: bytes) -> Path:
        path = self.folder / name
        path.write_bytes(content)
        return path

    def test_an_fbx_without_skin_becomes_objects(self) -> None:
        client = FakeClient({"node_path": "/obj/prop_fbx"})
        path = self._file("prop.fbx", b"Kaydara FBX Binary Geometry Mesh")
        answer = houdini_import.create_native_import_in_context(path, client=client)  # pyright: ignore
        self.assertEqual(answer["result"]["node_path"], "/obj/prop_fbx")
        self.assertIn("importFBX", client.codes[0])

    def test_a_skinned_fbx_stays_a_kinefx_character(self) -> None:
        client = FakeClient({"node_path": "/obj/geo1/character"})
        path = self._file("char.fbx", b"Kaydara FBX Binary Deformer Skin Cluster")
        self.assertIsNone(object_import.import_as_objects(path, "char", client=client))  # pyright: ignore
        self.assertEqual(client.codes, [])
        houdini_import.create_import_node("/obj/geo1", path, client=client)  # pyright: ignore
        self.assertIn("fbxcharacterimport", client.codes[0])

    def test_a_skinned_fbx_keeps_the_numbers_of_the_file(self) -> None:
        client = FakeClient({"node_path": "/obj/geo1/character"})
        path = self._file("char.fbx", b"Kaydara FBX Binary Deformer Skin Cluster")
        houdini_import.create_import_node("/obj/geo1", path, client=client)  # pyright: ignore
        houdini_import.create_native_import_in_context(path, client=client)  # pyright: ignore
        self.assertEqual(len(client.codes), 2)
        for code in client.codes:
            self.assertIn('_node.parm("convertunits").set(0)', code)

    def test_a_portable_path_is_read_behind_its_token_and_stored_as_is(self) -> None:
        client = FakeClient({"node_path": "/obj/prop_fbx"})
        self._file("char.fbx", b"Kaydara FBX Binary Deformer Skin Cluster")
        self._file("prop.fbx", b"Kaydara FBX Binary Geometry Mesh")

        with mock.patch("core.paths.get_flux_root", return_value=self.folder):
            character = object_import.import_as_objects("$FLUX/char.fbx", "char", client=client)  # pyright: ignore
            prop = object_import.import_as_objects("$FLUX/prop.fbx", "prop", client=client)  # pyright: ignore

        self.assertIsNone(character)
        self.assertIsNotNone(prop)
        self.assertIn("FILE = '$FLUX/prop.fbx'", client.codes[0])

    def test_an_alembic_without_camera_stays_a_geometry_node(self) -> None:
        client = FakeClient({"node_path": ""})
        self.assertIsNone(object_import.import_as_objects("/tmp/a.abc", "a", client=client))  # pyright: ignore

    def test_an_alembic_houdini_cannot_read_stays_a_geometry_node(self) -> None:
        client = mock.Mock()
        client.run.return_value = {"ok": False, "error": "no such file"}
        self.assertIsNone(object_import.import_as_objects("/tmp/a.abc", "a", client=client))

    def test_other_formats_ask_nothing(self) -> None:
        client = FakeClient({})
        self.assertIsNone(object_import.import_as_objects("/tmp/a.obj", "a", client=client))  # pyright: ignore
        self.assertEqual(client.codes, [])


if __name__ == "__main__":
    unittest.main()

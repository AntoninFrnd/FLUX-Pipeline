# Import of a scene into the open DCC: files of the project only, a limited Houdini license never spreads unasked.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from core import paths
from dcc.houdini import houdini_import, scene_import
from dcc.maya import maya_hub
from fastapi import FastAPI
from fastapi.testclient import TestClient
from routers import dcc


class FakeHoudini:
    def __init__(self) -> None:
        self.code = ""

    def run(self, code: str) -> dict[str, Any]:
        self.code = code
        return {"ok": True, "result": {"merged": True}}


class SceneImport(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.project = self.root / "PROJ"
        self.project.mkdir()
        (self.project / "shot.hip").write_bytes(b"070707")
        (self.project / "renamed.hip").write_bytes(b"HouNC.1")
        (self.project / "shot.ma").write_text("//Maya ASCII", encoding="utf-8")
        (self.root / "outside.hip").write_bytes(b"070707")
        (self.root / "outside.ma").write_text("//Maya ASCII", encoding="utf-8")

        patcher = mock.patch.object(paths, "get_project_path", side_effect=lambda name: self.root / name)
        patcher.start()
        self.addCleanup(patcher.stop)

        # Never the Houdini open on this machine.
        patcher = mock.patch.object(houdini_import, "use_workspace", return_value={"ok": True})
        self.use_workspace = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(paths, "get_flux_root", return_value=self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

        app = FastAPI()
        app.include_router(dcc.router, prefix="/dcc")
        self.client = TestClient(app)

    def _post(self, rel_path: str, **extra: object) -> tuple[int, FakeHoudini]:
        houdini = FakeHoudini()
        with mock.patch.object(scene_import, "houdini_client", houdini):
            response = self.client.post(
                "/dcc/houdini/import/scene", json={"project": "PROJ", "rel_path": rel_path, **extra}
            )
        return response.status_code, houdini

    def test_the_scene_is_merged_never_opened(self) -> None:
        status, houdini = self._post("shot.hip")

        self.assertEqual(status, 200)
        compile(houdini.code, "<merge>", "exec")
        self.assertIn("hou.hipFile.merge(SCENE)", houdini.code)
        self.assertNotIn("hipFile.load", houdini.code)
        self.use_workspace.assert_called_once_with(self.root)

    def test_a_closed_houdini_is_reported_before_the_import(self) -> None:
        self.use_workspace.return_value = {"ok": False, "error": "refused"}
        status, houdini = self._post("shot.hip")
        self.assertEqual((status, houdini.code), (503, ""))

    def test_a_non_commercial_scene_is_known_by_its_content(self) -> None:
        self.assertIn("SCENE_LICENSE = 'Apprentice'\nACCEPT_LICENSE = False", self._post("renamed.hip")[1].code)
        self.assertIn("ACCEPT_LICENSE = True", self._post("renamed.hip", accept_license=True)[1].code)
        self.assertIn("SCENE_LICENSE = ''", self._post("shot.hip")[1].code)

    def test_only_a_houdini_scene_of_the_project(self) -> None:
        for rel_path, expected in (("../outside.hip", 404), ("gone.hip", 404), ("shot.ma", 400)):
            status, houdini = self._post(rel_path)
            self.assertEqual((status, houdini.code), (expected, ""), rel_path)

    def test_maya_refuses_a_file_outside_the_project(self) -> None:
        with (
            mock.patch.object(dcc, "maya_target", new=mock.AsyncMock(return_value=7001)),
            mock.patch.object(maya_hub, "import_into_maya", return_value={"ok": True}) as imported,
        ):
            inside = self.client.post("/dcc/maya/import", json={"project_name": "PROJ", "rel_path": "shot.ma"})
            outside = self.client.post("/dcc/maya/import", json={"project_name": "PROJ", "rel_path": "../outside.ma"})

        self.assertEqual((inside.status_code, outside.status_code, imported.call_count), (200, 404, 1))


if __name__ == "__main__":
    unittest.main()

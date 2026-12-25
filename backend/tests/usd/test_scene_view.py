"""The 3D window: one kept ready, a file of the project shown in it, and clear refusals."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from features.usd import scene_view
from routers import usd_assembler


def _running() -> MagicMock:
    process = MagicMock()
    process.poll.return_value = None
    return process


class SceneViewTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.houdini = self.root / "Houdini"
        python = self.houdini / "python313"
        (python / "lib" / "site-packages" / "pxr" / "Usdviewq").mkdir(parents=True)
        (python / "python.exe").touch()
        hython = self.houdini / "bin" / "hython.exe"
        self.find = self._patch("features.usd.scene_view.launcher.find_next_to", return_value=hython)
        self.popen = self._patch("features.usd.scene_view.subprocess.Popen", side_effect=lambda *_a, **_k: _running())
        self._patch("features.usd.scene_view._viewer", new=None)

    def _patch(self, name: str, **options: object) -> MagicMock:
        patcher = patch(name, **options)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_the_prepared_window_shows_the_file(self) -> None:
        scene_view.prepare_scene_view()
        scene_view.open_scene_view(Path("shot.usda"))
        self.popen.assert_called_once()
        viewer = scene_view._viewer
        assert viewer
        viewer.process.stdin.write.assert_called_once_with("shot.usda\n")

    def test_a_dead_window_is_started_again(self) -> None:
        scene_view.prepare_scene_view()
        viewer = scene_view._viewer
        assert viewer
        viewer.process.poll.return_value = 1
        scene_view.open_scene_view(Path("shot.usda"))
        self.assertEqual(self.popen.call_count, 2)

    def test_no_houdini_or_one_without_usdview_is_said(self) -> None:
        self.find.return_value = None
        with self.assertRaises(scene_view.NoViewerError):
            scene_view.prepare_scene_view()
        self.find.return_value = self.root / "Other" / "bin" / "hython.exe"
        with self.assertRaises(scene_view.NoViewerError):
            scene_view.prepare_scene_view()


class SceneViewRouteTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / "demo"
        self.project.mkdir()
        (self.project / "shot.usda").touch()
        (self.project / "notes.txt").touch()
        (self.project.parent / "outside.usda").touch()
        app = FastAPI()
        app.include_router(usd_assembler.router)
        self.client = TestClient(app)
        for name, options in (
            ("routers.usd_assembler._resolve_project", {"return_value": ("demo", self.project)}),
            ("routers.usd_assembler.scene_view.open_scene_view", {}),
        ):
            patcher = patch(name, **options)
            self.open_scene_view = patcher.start()
            self.addCleanup(patcher.stop)

    def _open(self, file: str) -> int:
        return self.client.post("/view", json={"project": "demo", "file": file}).status_code

    def test_only_a_usd_of_the_project_opens(self) -> None:
        self.assertEqual(self._open("shot.usda"), 200)
        self.open_scene_view.assert_called_once_with((self.project / "shot.usda").resolve())
        self.assertEqual(self._open("../outside.usda"), 403)
        self.assertEqual(self._open("notes.txt"), 404)
        self.assertEqual(self._open("missing.usda"), 404)

    def test_no_houdini_is_a_clear_refusal(self) -> None:
        self.open_scene_view.side_effect = scene_view.NoViewerError("pas de Houdini")
        answer = self.client.post("/view", json={"project": "demo", "file": "shot.usda"})
        self.assertEqual((answer.status_code, answer.json()["detail"]), (409, "pas de Houdini"))


if __name__ == "__main__":
    unittest.main()

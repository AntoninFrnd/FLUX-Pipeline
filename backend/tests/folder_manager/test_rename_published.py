# test_rename_published.py - a folder that holds publishes is neither renamed nor moved; the rest still is.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient

import main

VARIANT = "assets/char/dingo/model/main"


class RenamePublished(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        projects = Path(folder.name)
        self.project = projects / "PROJ"
        self._write(f"{VARIANT}/v001/dingo_v001.fbx")
        self._write(f"{VARIANT}/live/dingo_live.fbx")

        patch = mock.patch("routers.folder_manager.get_project_path", side_effect=lambda name: projects / name)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = TestClient(main.app)

    def _write(self, rel: str) -> None:
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")

    def _patch(self, rel: str, **change: str) -> Any:
        path = Path(rel)
        subpath = "" if path.parent == Path() else path.parent.as_posix()
        body = {"project": "PROJ", "subpath": subpath, "name": path.name, **change}
        return self.client.patch("/folder/items", json=body)

    def test_everything_around_a_publish_is_refused(self) -> None:
        published = ("assets", "assets/char/dingo", VARIANT, f"{VARIANT}/v001", f"{VARIANT}/v001/dingo_v001.fbx")
        for rel in published:
            with self.subTest(rel=rel):
                answer = self._patch(rel, new_name="other")
                self.assertEqual(answer.status_code, 409)
                self.assertIn("publish", answer.json()["detail"])
                self.assertTrue((self.project / rel).exists())

    def test_a_move_is_refused_and_leaves_no_new_folder(self) -> None:
        answer = self._patch("assets/char/dingo", new_subpath="assets/prop")
        self.assertEqual(answer.status_code, 409)
        self.assertFalse((self.project / "assets/prop").exists())

    def test_a_deleted_file_comes_back_even_at_the_project_root(self) -> None:
        self._write("notes.txt")
        body = {"project": "PROJ", "subpath": "", "name": "notes.txt"}
        archived = self.client.request("DELETE", "/folder/items", json=body).json()["archived_as"]
        self.assertFalse((self.project / "notes.txt").exists())
        self.assertEqual(self._patch(archived, new_subpath="").status_code, 200)
        self.assertTrue((self.project / "notes.txt").exists())

    def test_a_folder_without_publish_is_renamed(self) -> None:
        self._write("assets/char/cat/model/main/work/w001/cat_w001.ma")
        (self.project / "assets/char/cat/model/main/v001").mkdir()
        self.assertEqual(self._patch("assets/char/cat", new_name="lion").status_code, 200)
        self.assertTrue((self.project / "assets/char/lion/model/main/work").is_dir())

    def test_an_archived_publish_is_restored(self) -> None:
        self._write("ARCHIVE/2026-12-01_EVA/assets/char/fox/model/main/v001/fox_v001.fbx")
        answer = self._patch("ARCHIVE/2026-12-01_EVA/assets/char/fox", new_subpath="assets/char")
        self.assertEqual(answer.status_code, 200)
        self.assertTrue((self.project / "assets/char/fox/model/main/v001/fox_v001.fbx").is_file())


if __name__ == "__main__":
    unittest.main()

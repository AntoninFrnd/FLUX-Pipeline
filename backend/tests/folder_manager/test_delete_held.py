# test_delete_held.py - a delete that meets a held file answers an error, never "deleted"; an item goes to ARCHIVE.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

import main


@unittest.skipUnless(os.name == "nt", "only Windows refuses to delete an open file")
class DeleteHeldFile(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        projects = Path(folder.name)
        self.project = projects / "PROJ"
        self.held = self.project / "shot" / "held.ma"
        self.held.parent.mkdir(parents=True)
        self.held.write_text("x", encoding="utf-8")

        self.set_current = mock.Mock()
        # Role gates are tested in tests/roles; here the active user may delete.
        patches = [
            mock.patch("features.roles.api.require", return_value=None),
            mock.patch("routers.folder_manager.project_exists", return_value=True),
            mock.patch("routers.folder_manager.get_projects_dir", return_value=projects),
            mock.patch("routers.folder_manager.get_project_path", side_effect=lambda name: projects / name),
            mock.patch("utils.project_utils.get_current_project", return_value="PROJ"),
            mock.patch("utils.project_utils.set_current_project", self.set_current),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.client = TestClient(main.app)

    def test_project_delete_fails_and_stays_the_current_project(self) -> None:
        with self.held.open():
            answer = self.client.delete("/folder/projects/PROJ")
        self.assertEqual(answer.status_code, 500)
        self.assertIn("held.ma", answer.json()["detail"])
        self.assertTrue(self.held.exists())
        self.set_current.assert_not_called()

        self.assertEqual(self.client.delete("/folder/projects/PROJ").status_code, 200)
        self.assertFalse(self.project.exists())
        self.set_current.assert_called_once_with("")

    def test_item_delete_fails_and_moves_nothing(self) -> None:
        item = {"project": "PROJ", "subpath": "", "name": "shot"}
        with self.held.open():
            answer = self.client.request("DELETE", "/folder/items", json=item)
        self.assertEqual(answer.status_code, 500)
        self.assertIn("held.ma est ouvert dans un logiciel", answer.json()["detail"])
        self.assertTrue(self.held.exists())
        self.assertEqual(list(self.project.rglob("held.ma")), [self.held])

        self.assertEqual(self.client.request("DELETE", "/folder/items", json=item).status_code, 200)
        self.assertFalse(self.held.parent.exists())
        archived = list((self.project / "ARCHIVE").glob("*/shot/held.ma"))
        self.assertEqual(len(archived), 1)

        inside = archived[0].relative_to(self.project)
        item = {"project": "PROJ", "subpath": inside.parent.as_posix(), "name": "held.ma"}
        self.assertEqual(self.client.request("DELETE", "/folder/items", json=item).status_code, 200)
        self.assertFalse(archived[0].exists())


if __name__ == "__main__":
    unittest.main()

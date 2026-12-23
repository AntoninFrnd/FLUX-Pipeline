"""Who is on a project: the lists, the active project and the routes only show an artist their own projects."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from features.roles import api as roles
from routers import accounts, files, folder_manager, project, system
from routers import roles as roles_router

PIPE_ARTISTS = ("ADAM", "BOB", "EVA")


class ProjectArtistsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("NEW", "OLD"):
            (self.root / "DOSSIER_PROJETS" / name / "_flux_setup").mkdir(parents=True)
        for name in PIPE_ARTISTS:
            (self.root / "user_spec" / name).mkdir(parents=True)

        self.user = "ADAM"
        self.last_project = "NEW"
        self.entry = None
        for patch in (
            mock.patch("core.paths.get_flux_root", return_value=self.root),
            mock.patch("core.config.get_current_user", side_effect=lambda: self.user),
            mock.patch("core.config.get_last_project", side_effect=lambda: self.last_project),
            mock.patch("core.config.set_last_project", side_effect=self.remember_project),
            mock.patch("utils.user_utils.list_users", return_value=list(PIPE_ARTISTS)),
            mock.patch("features.accounts.api.current_sup_entry", side_effect=lambda: self.entry),
        ):
            patch.start()
            self.addCleanup(patch.stop)

        old_roles = {"created_by": "ADAM", "members": {"ADAM": "supervisor"}}
        self.project_path("OLD", "_flux_setup", "roles.json").write_text(json.dumps(old_roles), encoding="utf-8")
        roles.init_project_roles("NEW", "ADAM")

        app = FastAPI()
        app.include_router(roles_router.router, prefix="/roles")
        app.include_router(project.router, prefix="/project")
        app.include_router(folder_manager.router, prefix="/folder-manager")
        app.include_router(accounts.router, prefix="/settings")
        app.include_router(files.router, prefix="/files")
        app.include_router(system.router, prefix="/system")
        self.client = TestClient(app)

    def project_path(self, *parts: str) -> Path:
        return self.root.joinpath("DOSSIER_PROJETS", *parts)

    def remember_project(self, name: str) -> None:
        self.last_project = name

    def projects(self) -> list[str]:
        return self.client.get("/folder-manager/projects").json()["projects"]

    def test_an_artist_only_sees_their_projects(self):
        self.assertEqual(self.projects(), ["NEW", "OLD"])
        self.user = "EVA"
        self.assertEqual(self.projects(), ["OLD"])

    def test_adding_then_removing_an_artist(self):
        added = self.client.put("/roles/NEW", json={"user": "EVA", "role": "artist"}).json()
        self.assertEqual([m["name"] for m in added["members"]], ["ADAM", "EVA"])
        self.assertEqual(added["others"], ["BOB"])
        self.assertTrue(self.project_path("NEW", "user", "EVA").is_dir())

        removed = self.client.delete("/roles/NEW/EVA").json()
        self.assertEqual([m["name"] for m in removed["members"]], ["ADAM"])
        self.assertTrue(self.project_path("NEW", "user", "EVA").is_dir())

    def test_an_artist_cannot_add_themself(self):
        self.user = "EVA"
        self.assertEqual(self.client.put("/roles/NEW", json={"user": "EVA", "role": "artist"}).status_code, 403)

    def test_the_active_project_follows_the_artist(self):
        self.user = "EVA"
        self.assertEqual(self.client.get("/project/current").json(), {"project": "OLD"})
        self.assertEqual(self.last_project, "OLD")
        self.assertEqual(self.client.put("/project/current", json={"project": "NEW"}).status_code, 403)

    def test_an_artist_on_no_project_has_no_active_project(self):
        self.client.delete("/roles/OLD/EVA")
        self.user = "EVA"
        self.assertEqual(self.projects(), [])
        self.assertEqual(self.client.get("/project/current").json(), {"project": None})

    def test_a_supervisor_inside_an_account_keeps_the_project_of_the_entry(self):
        self.user = "EVA"
        self.entry = {"project": "NEW", "user": "EVA", "by": "ADAM"}
        self.assertIn("NEW", self.projects())

    def test_users_of_a_project(self):
        self.assertEqual(self.client.get("/settings/users").json()["users"], list(PIPE_ARTISTS))
        self.assertEqual(self.client.get("/settings/users", params={"project": "NEW"}).json()["users"], ["ADAM"])

    def test_the_files_of_another_project_are_refused(self):
        self.assertEqual(self.client.get("/files/projects/NEW/browse").status_code, 200)
        self.user = "EVA"
        self.assertEqual(self.client.get("/files/projects/NEW/browse").status_code, 403)
        self.assertEqual(self.client.get("/files/projects/OLD/browse").status_code, 200)

    def test_the_disk_page_only_shows_their_projects(self):
        self.user = "EVA"
        view = self.client.post("/system/disk-usage/refresh").json()
        self.assertEqual([row["project"] for row in view["by_project"]], ["OLD"])

    def test_deleting_the_only_supervisor_leaves_a_project_to_claim(self):
        self.last_project = "OLD"
        roles.set_role("OLD", "BOB", "supervisor")
        self.user = "BOB"
        self.assertEqual(self.projects(), ["OLD"])
        self.assertEqual(self.client.delete("/settings/users/ADAM", params={"project": "OLD"}).status_code, 200)
        self.assertEqual(self.projects(), ["NEW", "OLD"])
        self.assertEqual(roles.claim_supervisor("NEW")["members"], {"BOB": "supervisor"})
        self.assertEqual(roles.read_roles("OLD")["members"], {"BOB": "supervisor"})

    def test_an_unreachable_folder_is_not_an_empty_list(self):
        with mock.patch("routers.folder_manager.get_flux_root", return_value=self.root / "gone"):
            self.assertEqual(self.client.get("/folder-manager/projects").status_code, 503)


if __name__ == "__main__":
    unittest.main()

"""ProjectRoles on a temporary roles.json, with fake ports."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from flux_roles.core.errors import RoleError
from flux_roles.core.ports import any_non_empty_name, no_entry_refusal, same_name
from flux_roles.services.project_roles import ProjectRoles


class _Project(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.file = Path(self._tmp.name) / "PROJ" / "roles.json"
        self.file.parent.mkdir()
        self.user = "ADAM"
        self.legacy = []
        self.refusal = no_entry_refusal
        self.current_name = same_name

    def roles(self):
        return ProjectRoles(
            location=lambda project: self.file,
            active_user=lambda: self.user,
            legacy_supervisors=lambda: self.legacy,
            current_name=lambda name: self.current_name(name),
            entry_refusal=lambda project, user: self.refusal(project, user),
            valid_name=any_non_empty_name,
        )


class ProjectRolesTests(_Project):
    def test_creator_is_supervisor_and_others_artists(self):
        self.roles().init_project("PROJ", "adam")
        self.assertEqual(self.roles().role_of("PROJ", "ADAM"), "supervisor")
        self.assertEqual(self.roles().role_of("PROJ", "eva"), "artist")
        self.assertIsNone(self.roles().role_of("PROJ", None))
        self.assertEqual(json.loads(self.file.read_text("utf-8"))["created_by"], "ADAM")

    def test_set_role_writes_the_actor(self):
        self.roles().init_project("PROJ", "ADAM")
        roles = self.roles().set_role("PROJ", "eva", "lead")
        self.assertEqual(roles["members"]["EVA"], "lead")
        self.assertEqual(json.loads(self.file.read_text("utf-8"))["updated_by"], "ADAM")

    def test_require_tells_the_needed_role(self):
        self.roles().init_project("PROJ", "ADAM")
        self.user = "EVA"
        with self.assertRaisesRegex(RoleError, "Role Lead requis sur PROJ \\(tu es Artist\\)"):
            self.roles().require("PROJ", "hard_delete")
        self.user = None
        with self.assertRaisesRegex(RoleError, "Connecte-toi"):
            self.roles().require("PROJ", "edit_entity")

    def test_legacy_project_takes_the_studio_supervisors(self):
        self.legacy = ["milo", " "]
        roles = self.roles().read("PROJ")
        self.assertTrue(roles["legacy"])
        self.assertEqual(roles["members"], {"MILO": "supervisor"})

    def test_claim_only_without_supervisor(self):
        self.roles().init_project("PROJ", None)
        self.assertEqual(self.roles().claim_supervisor("PROJ")["members"], {"ADAM": "supervisor"})
        self.user = "EVA"
        with self.assertRaises(RoleError):
            self.roles().claim_supervisor("PROJ")

    def test_renamed_artist_keeps_the_role(self):
        self.roles().init_project("PROJ", "ADAM")
        self.current_name = lambda name: "ADAMO" if name == "ADAM" else name
        self.assertEqual(self.roles().role_of("PROJ", "ADAMO"), "supervisor")

    def test_entry_refusal_blocks_everything(self):
        self.roles().init_project("PROJ", "ADAM")
        self.refusal = lambda project, user: "hors de l'entree"
        self.assertFalse(self.roles().can("PROJ", "edit_entity"))
        with self.assertRaisesRegex(RoleError, "hors de l'entree"):
            self.roles().set_role("PROJ", "EVA", "lead")

    def test_no_root_reads_as_legacy_empty(self):
        def no_root(project):
            raise RuntimeError("no root")

        roles = ProjectRoles(no_root, lambda: "A", list, same_name, no_entry_refusal, any_non_empty_name)
        self.assertEqual(roles.read("PROJ"), {"created_by": None, "members": {}, "members_only": False, "legacy": True})

    def test_summary_lists_users_and_rights(self):
        self.roles().init_project("PROJ", "ADAM")
        body = self.roles().summary("PROJ", ["eva"])
        self.assertEqual(body["me"]["role"], "supervisor")
        self.assertTrue(body["me"]["can"]["delete_project"])
        self.assertEqual([member["name"] for member in body["members"]], ["ADAM"])
        self.assertEqual(body["others"], ["EVA"])
        self.assertFalse(body["can_claim"])


class WhoIsOnTheProjectTests(_Project):
    def older_project(self):
        self.file.write_text(json.dumps({"created_by": "ADAM", "members": {"ADAM": "supervisor"}}), "utf-8")

    def test_a_new_project_has_only_its_artists(self):
        self.roles().init_project("PROJ", "ADAM")
        self.assertFalse(self.roles().is_on_project("PROJ", "eva"))
        self.roles().set_role("PROJ", "EVA", "artist")
        self.assertTrue(self.roles().is_on_project("PROJ", "eva"))
        self.assertEqual(self.roles().people("PROJ", ["ADAM", "EVA", "BOB"]), ["ADAM", "EVA"])

    def test_an_older_project_has_everyone_even_after_a_role_change(self):
        self.older_project()
        self.roles().set_role("PROJ", "EVA", "lead")
        self.assertTrue(self.roles().is_on_project("PROJ", "BOB"))
        self.assertEqual(self.roles().people("PROJ", ["BOB", "EVA"]), ["ADAM", "BOB", "EVA"])

    def test_removing_from_an_older_project_keeps_the_others(self):
        self.older_project()
        roles = self.roles().remove("PROJ", "eva", ["ADAM", "EVA", "BOB"])
        self.assertEqual(roles["members"], {"ADAM": "supervisor", "BOB": "artist"})
        self.assertFalse(self.roles().is_on_project("PROJ", "EVA"))

    def test_who_may_remove(self):
        self.roles().init_project("PROJ", "ADAM")
        self.roles().set_role("PROJ", "LEO", "lead")
        self.roles().set_role("PROJ", "EVA", "artist")
        for actor, target in (("EVA", "LEO"), ("LEO", "ADAM"), ("ADAM", "ADAM"), ("", "EVA")):
            with self.subTest(actor=actor, target=target), self.assertRaises(RoleError):
                self.roles().remove("PROJ", target, [], actor=actor)
        self.assertNotIn("EVA", self.roles().remove("PROJ", "EVA", [], actor="LEO")["members"])

    def test_forgetting_the_last_supervisor_opens_the_project(self):
        self.roles().init_project("PROJ", "ADAM")
        self.assertFalse(self.roles().is_on_project("PROJ", "EVA"))
        self.roles().forget("PROJ", "adam")
        self.assertEqual(self.roles().read("PROJ")["members"], {})
        self.assertTrue(self.roles().is_on_project("PROJ", "EVA"))

    def test_a_project_without_supervisor_is_open_to_all(self):
        self.roles().init_project("PROJ", None)
        self.assertTrue(self.roles().is_on_project("PROJ", "EVA"))

    def test_nobody_logged_in_sees_the_project(self):
        self.roles().init_project("PROJ", "ADAM")
        self.user = None
        self.assertTrue(self.roles().is_on_project("PROJ"))


if __name__ == "__main__":
    unittest.main()

# test_accounts_core.py - the accounts door on FLUX (user_spec/ records, config prefs, alias table) and the account routes.
# The rules themselves are tested in bricks/flux_accounts/tests. Runs on a temporary user_spec/ (core.paths.get_users_dir
# patched) and an in-memory prefs dict, so nothing touches the real workspace or config.json.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from features.accounts import api as accounts
from utils import user_utils as uu


class _TempWorkspace(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.users = self.root / "user_spec"
        self.users.mkdir()
        self.prefs: dict = {}
        self.active = {"name": "ALICE"}
        patches = [
            mock.patch("core.paths.get_users_dir", return_value=self.users),
            mock.patch("core.config.get", side_effect=lambda k, d=None: self.prefs.get(k, d)),
            mock.patch("core.config.set", side_effect=lambda k, v: self.prefs.__setitem__(k, v)),
            mock.patch("core.config.get_current_user", side_effect=lambda: self.active["name"]),
            mock.patch("core.config.set_current_user",
                       side_effect=lambda n: self.active.__setitem__("name", n)),
            mock.patch("core.paths.set_config_username"),
            mock.patch("routers.settings.set_config_username"),
            mock.patch("routers.accounts.set_config_username"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for name in ("ALICE", "BOB"):
            (self.users / name).mkdir()


class PasswordDoorTests(_TempWorkspace):
    def test_hash_lands_in_user_settings_never_plain(self):
        accounts.set_password("ALICE", "abcd")
        stored = (self.users / "ALICE" / "UserSettings" / "User.json").read_text("utf-8")
        self.assertIn(accounts.PASSWORD_KEY, stored)
        self.assertNotIn("abcd", stored)
        self.assertFalse(accounts.can_enter("ALICE", "nope"))
        self.assertTrue(accounts.can_enter("ALICE", "abcd"))
        self.assertTrue(accounts.read_profile("ALICE")["has_password"])

    def test_remember_is_kept_in_the_machine_prefs(self):
        accounts.set_password("BOB", "first")
        accounts.remember_on_this_pc("BOB")
        self.assertIn("BOB", self.prefs["remembered_users"])
        self.assertTrue(accounts.can_enter("BOB", None))
        accounts.forget_on_this_pc("BOB")
        self.assertFalse(accounts.can_enter("BOB", None))


class FirstLaunchProfilesTests(_TempWorkspace):
    def setUp(self):
        super().setUp()
        from routers import accounts as accounts_router
        app = FastAPI()
        app.include_router(accounts_router.router, prefix="/settings")
        self.client = TestClient(app)
        self.first = mock.patch("core.config.is_first_launch", return_value=True)
        self.set_root = mock.patch("routers.accounts.set_flux_root")
        for p in (mock.patch("routers.accounts.reset_repository"),
                  mock.patch("routers.accounts.reset_storage")):
            p.start()
            self.addCleanup(p.stop)
        self.first_mock = self.first.start()
        self.addCleanup(self.first.stop)
        self.set_root_mock = self.set_root.start()
        self.addCleanup(self.set_root.stop)

    def test_lists_existing_artists_of_the_chosen_directory(self):
        accounts.set_password("BOB", "abcd")
        r = self.client.post("/settings/users/profiles-at", json={"path": str(self.root)})
        self.assertEqual(r.status_code, 200)
        by_id = {p["id"]: p for p in r.json()["profiles"]}
        self.assertEqual(set(by_id), {"ALICE", "BOB"})
        self.assertTrue(by_id["BOB"]["has_password"])
        self.set_root_mock.assert_called_once_with(self.root)

    def test_new_folder_is_left_untouched(self):
        empty = self.root / "new_team"
        empty.mkdir()
        r = self.client.post("/settings/users/profiles-at", json={"path": str(empty)})
        self.assertEqual(r.json()["profiles"], [])
        self.set_root_mock.assert_not_called()
        self.assertEqual(list(empty.iterdir()), [])

    def test_refused_after_first_launch(self):
        self.first_mock.return_value = False
        r = self.client.post("/settings/users/profiles-at", json={"path": str(self.root)})
        self.assertEqual(r.status_code, 409)
        self.set_root_mock.assert_not_called()


class RenameDoorTests(_TempWorkspace):
    def test_alias_table_sits_in_config_beside_user(self):
        accounts.rename_user("BOB", "ROBERT")
        self.assertTrue((self.root / "config" / "user_aliases.json").is_file())
        self.assertEqual(accounts.load_aliases(), {"BOB": "ROBERT"})
        self.assertTrue(accounts.same_user("bob", "ROBERT"))
        self.assertTrue(accounts.is_retired_name("BOB"))

    def test_retired_name_not_reusable(self):
        accounts.rename_user("BOB", "ROBERT")
        with self.assertRaises(accounts.AccountError):
            accounts.rename_user("ALICE", "BOB")
        accounts.rename_user("ROBERT", "BOB")       # his own old name: allowed
        self.assertEqual(accounts.load_aliases(), {"ROBERT": "BOB"})

    def test_active_user_follows(self):
        accounts.rename_user("ALICE", "ALICIA")
        self.assertEqual(self.active["name"], "ALICIA")
        self.assertEqual(self.prefs["username"], "ALICIA")

    def test_other_machine_follows_rename(self):
        # Another machine still has the old name saved: it follows the alias.
        accounts.rename_user("BOB", "ROBERT")
        self.assertEqual(accounts.follow_rename("bob"), "ROBERT")
        self.assertEqual(accounts.follow_rename("ALICE"), "ALICE")
        (self.users / "BOB").mkdir()                   # a live BOB folder again: keep it
        self.assertEqual(accounts.follow_rename("BOB"), "BOB")

    def test_alias_etag_changes_with_the_table(self):
        self.assertEqual(accounts.alias_etag('"v1"'), '"v1"')
        accounts.rename_user("BOB", "ROBERT")
        self.assertRegex(accounts.alias_etag('"v1"') or "", r'^"v1-a.+"$')
        self.assertIsNone(accounts.alias_etag(None))


class AccountRouteTests(_TempWorkspace):
    def setUp(self):
        super().setUp()
        from routers import accounts as accounts_router, settings as settings_router
        app = FastAPI()
        app.include_router(settings_router.router, prefix="/settings")
        app.include_router(accounts_router.router, prefix="/settings")
        self.client = TestClient(app)

    def test_create_artist_with_profile_and_password(self):
        res = self.client.post("/settings/users", json={
            "first_name": "Adam", "last_name": "Colin", "password": "abcd", "switch": False})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["id"], "ADAM_C")
        profile = accounts.read_profile("ADAM_C")
        self.assertEqual((profile["first_name"], profile["last_name"]), ("Adam", "Colin"))
        self.assertTrue(profile["has_password"])
        preview = self.client.post("/settings/users/id-preview",
                                   json={"first_name": "Adam", "last_name": "Camus"})
        self.assertEqual(preview.json()["id"], "ADAM_CA")

    def test_switch_needs_password(self):
        accounts.set_password("BOB", "abcd")
        res = self.client.put("/settings", json={"username": "BOB"})
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.active["name"], "ALICE")
        res = self.client.put("/settings", json={"username": "BOB", "password": "abcd", "remember": True})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(self.active["name"], "BOB")
        self.active["name"] = "ALICE"
        self.assertEqual(self.client.put("/settings", json={"username": "BOB"}).status_code, 200)

    def test_user_data_never_exposes_or_takes_the_hash(self):
        accounts.set_password("ALICE", "abcd")
        self.client.put("/settings/user-data", json={"password": {"hash": "00"}, "x": 1})
        data = self.client.get("/settings/user-data").json()
        self.assertNotIn("password", data)
        self.assertEqual(data["x"], 1)
        self.assertTrue(accounts.check_password("ALICE", "abcd"))

    def test_own_password_change_needs_current(self):
        accounts.set_password("ALICE", "abcd")
        res = self.client.put("/settings/user/password", json={"current": "bad", "new": "efgh"})
        self.assertEqual(res.status_code, 403)
        res = self.client.put("/settings/user/password", json={"current": "abcd", "new": ""})
        self.assertEqual(res.json(), {"has_password": False})

    def test_reset_and_manage_need_a_role(self):
        accounts.set_password("BOB", "abcd")
        refuse = mock.patch("features.roles.api.require",
                            side_effect=PermissionError("Réservé aux leads et superviseurs."))
        with refuse:
            res = self.client.post("/settings/users/BOB/reset-password", json={"project": "P"})
            self.assertEqual(res.status_code, 403)
            self.assertIn("superviseurs", res.json()["detail"])
            self.assertEqual(self.client.put("/settings/users/rename",
                                             json={"old": "BOB", "new": "X", "project": "P"}).status_code, 403)
            self.assertEqual(self.client.delete("/settings/users/BOB?project=P").status_code, 403)
            # Own account stays yours.
            self.assertEqual(self.client.put("/settings/users/rename",
                                             json={"old": "ALICE", "new": "ALICIA"}).status_code, 200)
        self.assertTrue(accounts.read_profile("BOB")["has_password"])
        self.assertEqual(self.client.post("/settings/users/BOB/reset-password", json={}).status_code, 403)
        with mock.patch("features.roles.api.require", return_value=None):
            res = self.client.post("/settings/users/BOB/reset-password", json={"project": "P"})
            self.assertEqual(res.status_code, 200, res.text)
        self.assertFalse(accounts.read_profile("BOB")["has_password"])

    def test_delete_refused_by_the_disk_is_a_500(self):
        held = PermissionError("settings.json is held")
        with mock.patch("features.roles.api.require", return_value=None), \
                mock.patch("core.paths.force_rmtree", side_effect=held):
            res = self.client.delete("/settings/users/BOB?project=P")
        self.assertEqual(res.status_code, 500, res.text)
        self.assertIn("settings.json is held", res.json()["detail"])

    def test_delete_bad_request_is_a_400(self):
        with mock.patch("features.roles.api.require", return_value=None):
            for name in ("ALICE", "NOBODY"):
                with self.subTest(name=name):
                    res = self.client.delete(f"/settings/users/{name}?project=P")
                    self.assertEqual(res.status_code, 400, res.text)

    def test_rename_refused_is_a_400(self):
        res = self.client.put("/settings/users/rename", json={"old": "ALICE", "new": "BOB"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("existe déjà", res.json()["detail"])

    def test_rename_by_first_and_last_name(self):
        # ADR 0079: a lead renames from first / last name, the id comes from the initials.
        allow = mock.patch("features.roles.api.require", return_value=None)
        with allow:
            res = self.client.post("/settings/users/rename-preview",
                                   json={"old": "BOB", "first_name": "Bob", "last_name": "Le Gall"})
            self.assertEqual(res.json()["id"], "BOB_LG")
            res = self.client.put("/settings/users/rename-by-name",
                                  json={"old": "BOB", "first_name": "Bob", "last_name": "Le Gall", "project": "P"})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(res.json()["id"], "BOB_LG")
            self.assertTrue(uu.user_exists("BOB_LG"))
            self.assertFalse(uu.user_exists("BOB"))
            self.assertEqual(accounts.resolve_user("BOB"), "BOB_LG")
            profile = accounts.read_profile("BOB_LG")
            self.assertEqual((profile["first_name"], profile["last_name"]), ("Bob", "Le Gall"))
            # Same person, same name: keeps the id (not BOB_L because BOB_LG is "taken").
            res = self.client.put("/settings/users/rename-by-name",
                                  json={"old": "BOB_LG", "first_name": "Bob", "last_name": "le gall", "project": "P"})
            self.assertEqual(res.json()["id"], "BOB_LG")
            self.assertEqual(accounts.read_profile("BOB_LG")["last_name"], "le gall")
            # No last name = the first name alone (his own old name BOB is his to take back).
            res = self.client.put("/settings/users/rename-by-name",
                                  json={"old": "BOB_LG", "first_name": "Bob", "last_name": "", "project": "P"})
            self.assertEqual(res.json()["id"], "BOB")
            # Someone else's name is never reused.
            res = self.client.post("/settings/users/rename-preview",
                                   json={"old": "BOB", "first_name": "Alice", "last_name": ""})
            self.assertEqual(res.json()["id"], "ALICE_1")
        refuse = mock.patch("features.roles.api.require", side_effect=PermissionError("Réservé aux leads."))
        with refuse:
            res = self.client.put("/settings/users/rename-by-name",
                                  json={"old": "BOB", "first_name": "Robert", "last_name": "X", "project": "P"})
            self.assertEqual(res.status_code, 403)


if __name__ == "__main__":
    unittest.main()

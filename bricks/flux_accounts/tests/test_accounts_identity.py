"""The workstation's identity, the supervisor entry, and renames that never give away a history."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_accounts.core.errors import AccountError
from flux_accounts.core.ports import any_non_empty_name
from flux_accounts.infrastructure.account_folder import FolderRecords
from flux_accounts.services.aliases import Aliases
from flux_accounts.services.artist_rename import ArtistRename
from flux_accounts.services.local_identity import ENTRY_KEY, LocalIdentity
from flux_runtime.json_files import FilePrefs


class _Folder(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        for name in ("ALICE", "BOB", "SUP"):
            (self.folder / name).mkdir()
        self.active = {"name": "ALICE"}
        self.records = FolderRecords(self.folder)
        self.prefs = FilePrefs(self.folder / "prefs.json")
        self.aliases = Aliases(location=lambda: self.folder / "aliases.json", records=self.records)
        self.identity = LocalIdentity(
            prefs=self.prefs, active_user=lambda: self.active["name"], aliases=self.aliases, records=self.records
        )
        self.renames = self.renames_with(any_non_empty_name)

    def renames_with(self, valid_name):
        return ArtistRename(records=self.records, aliases=self.aliases, identity=self.identity, valid_name=valid_name)


class LocalIdentityTests(_Folder):
    def test_identity_defaults_to_active_user(self):
        self.assertEqual(self.identity.local_identity(), "ALICE")
        self.identity.set_local_identity("bob")
        self.assertEqual(self.identity.local_identity(), "BOB")

    def test_entry_and_its_refusal(self):
        self.identity.open_entry("PROJ", "bob", "sup")
        self.active["name"] = "BOB"
        self.assertEqual(self.identity.local_identity(), "SUP")
        self.assertEqual(self.identity.current_entry(), {"project": "PROJ", "user": "BOB", "by": "SUP"})
        self.assertIsNone(self.identity.refusal("PROJ"))
        self.assertIn("PROJ seulement", self.identity.refusal("OTHER") or "")
        self.assertIsNone(self.identity.refusal("OTHER", user="EVA"))

    def test_entry_of_another_active_user_is_not_running(self):
        self.prefs.set(ENTRY_KEY, {"project": "PROJ", "user": "EVA", "by": "SUP"})
        self.assertIsNone(self.identity.current_entry())
        self.assertIsNone(self.identity.refusal("OTHER"))

    def test_forget(self):
        self.identity.open_entry("PROJ", "BOB", "SUP")
        self.identity.forget()
        self.assertIsNone(self.prefs.get(ENTRY_KEY))
        self.assertEqual(self.identity.local_identity(), "ALICE")


class RenameTests(_Folder):
    def test_retired_name_not_reusable(self):
        self.renames.rename("BOB", "ROBERT")
        self.assertEqual(self.aliases.resolve_user("BOB"), "ROBERT")
        with self.assertRaises(AccountError):
            self.renames.rename("ALICE", "BOB")
        # His own old name: allowed.
        self.renames.rename("ROBERT", "BOB")
        self.assertEqual(self.aliases.table(), {"ROBERT": "BOB"})

    def test_refusals(self):
        for old, new in (("ALICE", ""), ("ALICE", "alice"), ("NOBODY", "X"), ("ALICE", "BOB")):
            with self.subTest(old=old, new=new), self.assertRaises(AccountError):
                self.renames.rename(old, new)
        with self.assertRaises(AccountError):
            self.renames_with(lambda name: False).rename("ALICE", "X")

    def test_identity_and_entry_follow(self):
        self.identity.open_entry("PROJ", "BOB", "SUP")
        self.renames.rename("SUP", "SUPER")
        self.active["name"] = "BOB"
        self.assertEqual(self.identity.local_identity(), "SUPER")
        entry = self.identity.current_entry()
        self.assertEqual(entry and entry["by"], "SUPER")


if __name__ == "__main__":
    unittest.main()

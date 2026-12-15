"""The alias table: rules, the file, and following a rename made on another workstation."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_accounts.core.aliases import can_take_name, clean_table, resolve_user, same_user, with_rename
from flux_accounts.infrastructure.account_folder import FolderRecords
from flux_accounts.services.aliases import Aliases


class AliasRuleTests(unittest.TestCase):
    def test_chain_is_flattened_and_rename_back(self):
        table = with_rename(with_rename({}, "A", "B"), "B", "C")
        self.assertEqual(table, {"A": "C", "B": "C"})
        self.assertTrue(same_user("a", "C", table))
        self.assertEqual(with_rename(table, "C", "A"), {"B": "A", "C": "A"})

    def test_resolve_keeps_non_names(self):
        table = {"OLD": "NEW"}
        self.assertEqual(resolve_user(" old ", table), "NEW")
        self.assertEqual(resolve_user("BOB", table), "BOB")
        self.assertIsNone(resolve_user(None, table))
        self.assertEqual(resolve_user(3, table), 3)

    def test_retired_name_only_for_its_owner(self):
        table = {"BOB": "ROBERT"}
        self.assertFalse(can_take_name("ALICE", "BOB", table))
        self.assertTrue(can_take_name("ROBERT", "bob", table))

    def test_clean_table_drops_bad_rows(self):
        self.assertEqual(clean_table({"aliases": {"a": "b", "c": "", "d": "D"}}), {"A": "B"})
        self.assertEqual(clean_table(["x"]), {})


class AliasesServiceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name)
        (self.folder / "ALICE").mkdir()
        (self.folder / "ROBERT").mkdir()
        self.aliases = Aliases(location=lambda: self.folder / "aliases.json", records=FolderRecords(self.folder))

    def test_record_then_follow(self):
        self.aliases.record_rename("bob", "robert")
        self.assertEqual(self.aliases.table(), {"BOB": "ROBERT"})
        self.assertEqual(self.aliases.follow_rename("bob"), "ROBERT")
        self.assertEqual(self.aliases.follow_rename("ALICE"), "ALICE")
        self.assertIsNone(self.aliases.follow_rename(None))
        # A live BOB folder again: the saved name is kept.
        (self.folder / "BOB").mkdir()
        self.assertEqual(self.aliases.follow_rename("BOB"), "BOB")

    def test_no_root_reads_empty(self):
        def no_root():
            raise RuntimeError("no root")

        aliases = Aliases(location=no_root, records=FolderRecords(self.folder))
        self.assertEqual(aliases.table(), {})
        self.assertIsNone(aliases.token())
        self.assertEqual(aliases.follow_rename("BOB"), "BOB")


if __name__ == "__main__":
    unittest.main()

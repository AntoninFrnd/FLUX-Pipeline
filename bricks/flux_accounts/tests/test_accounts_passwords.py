"""Passwords: the scrypt record, set / change / remove, remember on this PC, the cost upgrade."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from flux_accounts.core.passwords import PASSWORD_KEY, hash_password, record_in, verify_password
from flux_accounts.infrastructure.account_folder import FolderRecords
from flux_accounts.services.passwords import Passwords
from flux_runtime.json_files import FilePrefs


class RecordTests(unittest.TestCase):
    def test_hash_never_plain_and_verifies(self):
        record = hash_password("secret1")
        self.assertNotIn("secret1", str(record))
        self.assertTrue(verify_password("secret1", record))
        self.assertFalse(verify_password("secret2", record))
        self.assertNotEqual(record["salt"], hash_password("secret1")["salt"])
        self.assertEqual(record["n"], 2**17)

    def test_malformed_records_refused(self):
        for bad in (
            None,
            {},
            {"algo": "md5"},
            {"algo": "scrypt", "salt": "zz", "hash": "00", "n": 16384, "r": 8, "p": 1},
            {"algo": "scrypt", "salt": "00", "hash": "00", "n": 2**30, "r": 8, "p": 1},
        ):
            self.assertFalse(verify_password("x", bad))


class PasswordsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        folder = Path(self._tmp.name)
        for name in ("ALICE", "BOB"):
            (folder / name).mkdir()
        self.records = FolderRecords(folder)
        self.passwords = Passwords(records=self.records, prefs=FilePrefs(folder / "prefs.json"))

    def test_no_password_enters(self):
        self.assertFalse(self.passwords.has_password("ALICE"))
        self.assertTrue(self.passwords.check_password("ALICE", None))
        self.assertTrue(self.passwords.can_enter("ALICE", None))

    def test_set_change_remove(self):
        self.passwords.set_password("ALICE", "abcd")
        self.assertFalse(self.passwords.can_enter("ALICE", "nope"))
        self.assertTrue(self.passwords.can_enter("ALICE", "abcd"))
        self.passwords.set_password("ALICE", None)
        self.assertTrue(self.passwords.can_enter("ALICE", None))
        with self.assertRaises(ValueError):
            self.passwords.set_password("ALICE", "ab")

    def test_remember_revoked_by_new_password(self):
        self.passwords.set_password("BOB", "first")
        self.passwords.remember_on_this_pc("BOB")
        self.assertTrue(self.passwords.can_enter("BOB", None))
        self.passwords.set_password("BOB", "second")
        self.assertFalse(self.passwords.can_enter("BOB", None))
        self.passwords.remember_on_this_pc("BOB")
        self.passwords.forget_on_this_pc("BOB")
        self.assertFalse(self.passwords.can_enter("BOB", None))

    def _store_old_cost_record(self, user, password):
        salt = bytes(range(16))
        digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
        record = {"algo": "scrypt", "n": 2**14, "r": 8, "p": 1, "salt": salt.hex(), "hash": digest.hex()}
        self.records.write(user, {PASSWORD_KEY: record})
        return record

    def test_old_cost_is_upgraded_on_entry(self):
        self._store_old_cost_record("ALICE", "abcd")
        self.assertTrue(self.passwords.can_enter("ALICE", "abcd"))
        record = record_in(self.records.read("ALICE"))
        self.assertEqual(record["n"], 2**17)
        self.assertTrue(verify_password("abcd", record))

    def test_wrong_password_does_not_upgrade(self):
        old = self._store_old_cost_record("ALICE", "abcd")
        self.assertFalse(self.passwords.can_enter("ALICE", "nope"))
        self.assertEqual(record_in(self.records.read("ALICE")), old)


if __name__ == "__main__":
    unittest.main()

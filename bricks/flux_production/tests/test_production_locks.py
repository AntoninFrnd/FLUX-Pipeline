"""A locked sequence / shot cannot be edited, renamed or deleted."""

from __future__ import annotations

import copy
import unittest

from flux_production.core import locks as lock


def _prod():
    return {
        "sequences": [{"id": "s1", "name": "010"}, {"id": "s2", "name": "020"}],
        "shots": [
            {"id": "h1", "seq_id": "s1", "name": "0010", "frame_start": 1001},
            {"id": "h2", "seq_id": "s2", "name": "0010", "frame_start": 1001},
        ],
    }


class ProductionLock(unittest.TestCase):
    def test_lock_then_unlock_needs_the_phrase(self):
        p = _prod()
        lock.set_lock(p, "shot", "010", "0010", True, "adam")
        self.assertEqual(lock.lock_of(p, "shot", "010", "0010")["by"], "adam")
        with self.assertRaises(PermissionError):
            lock.set_lock(p, "shot", "010", "0010", False, "bob", "understand?")
        lock.set_lock(p, "shot", "010", "0010", False, "bob", "Understand")
        self.assertIsNone(lock.lock_of(p, "shot", "010", "0010"))

    def test_locked_seq_protects_its_shots_and_delete(self):
        p = _prod()
        lock.set_lock(p, "seq", "010", "", True, "adam")
        with self.assertRaises(lock.LockedError):
            lock.ensure_unlocked(p, "shot", "010", "0010")
        with self.assertRaises(lock.LockedError):
            lock.ensure_unlocked(p, "seq", "010")
        lock.ensure_unlocked(p, "shot", "020", "0010")

    def test_seq_with_a_locked_shot_cannot_be_deleted(self):
        p = _prod()
        lock.set_lock(p, "shot", "020", "0010", True, "adam")
        with self.assertRaises(lock.LockedError):
            lock.ensure_unlocked(p, "seq", "020")

    def test_save_restores_edited_and_removed_locked_records(self):
        prev = _prod()
        lock.set_lock(prev, "seq", "010", "", True, "adam")
        new = copy.deepcopy(prev)
        new["sequences"][0]["name"] = "999"  # rename of a locked seq
        new["shots"] = [s for s in new["shots"] if s["id"] != "h1"]  # its shot removed
        new["shots"][0]["frame_start"] = 2001  # unlocked shot edit kept
        restored = lock.keep_locked(new, prev)
        self.assertEqual(new["sequences"][0]["name"], "010")
        self.assertIn("h1", [s["id"] for s in new["shots"]])
        self.assertEqual(next(s for s in new["shots"] if s["id"] == "h2")["frame_start"], 2001)
        self.assertEqual(sorted(restored), ["0010", "010"])

    def test_step_progress_of_a_locked_shot_stays_editable(self):
        prev = _prod()
        lock.set_lock(prev, "shot", "010", "0010", True, "adam")
        new = copy.deepcopy(prev)
        new["shots"][0]["step_details"] = {"t1": {"status": "done"}}
        new["shots"][0]["frame_start"] = 5
        restored = lock.keep_locked(new, prev)
        self.assertEqual(new["shots"][0]["step_details"], {"t1": {"status": "done"}})
        self.assertEqual(new["shots"][0]["frame_start"], 1001)
        self.assertEqual(restored, ["0010"])

    def test_renamed_locker_is_not_an_edit(self):
        # The client gets locked.by with renames resolved (ADAM -> ADAM_FR, ADR 0079):
        # saving it back unchanged must not count as an edit of a locked shot (no toast loop).
        prev = _prod()
        lock.set_lock(prev, "shot", "010", "0010", True, "ADAM")
        new = copy.deepcopy(prev)
        new["shots"][0]["locked"]["by"] = "ADAM_FR"
        self.assertEqual(lock.keep_locked(new, prev), [])
        self.assertEqual(new["shots"][0]["locked"]["by"], "ADAM")  # stored lock kept

    def test_save_cannot_add_or_drop_a_lock(self):
        prev = _prod()
        lock.set_lock(prev, "shot", "020", "0010", True, "adam")
        new = copy.deepcopy(prev)
        new["shots"][0]["locked"] = {"by": "x"}  # lock smuggled in a save
        del new["shots"][1]["locked"]  # lock dropped by a stale client
        lock.keep_locked(new, prev)
        self.assertNotIn("locked", new["shots"][0])
        self.assertEqual(new["shots"][1]["locked"]["by"], "adam")


if __name__ == "__main__":
    unittest.main()

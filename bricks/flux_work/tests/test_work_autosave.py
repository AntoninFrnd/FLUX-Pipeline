# FLUX Work autosave (ADR 0090 point 6): rotating slots, the copy proposed at opening, recovery as the next version,
# the interval setting.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_work import WorkRef
from flux_work.infrastructure import autosave as au
from flux_work.infrastructure import work_store as ws


def _write(path: Path, body: bytes = b"hip", mtime: float | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class Slots(unittest.TestCase):
    def test_first_empty_slot_then_oldest(self):
        self.assertEqual(au.pick_slot({}), 0)
        self.assertEqual(au.pick_slot({0: 10.0}), 1)
        self.assertEqual(au.pick_slot({0: 10.0, 1: None, 2: 5.0}), 1)
        self.assertEqual(au.pick_slot({0: 30.0, 1: 10.0, 2: 20.0}), 1)

    def test_rotation_keeps_three_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "key"
            seen = []
            for i in range(7):
                path = au.next_slot_path(directory, ".hip")
                _write(path, mtime=1000.0 + i)
                seen.append(path.name)
            self.assertEqual(seen[:3], ["a0.hip", "a1.hip", "a2.hip"])
            self.assertEqual(seen[3:6], ["a0.hip", "a1.hip", "a2.hip"])  # oldest first
            self.assertEqual(len(list(directory.iterdir())), 3)

    def test_other_extension_replaces_the_slot_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            _write(directory / "a0.hip", mtime=1.0)
            _write(directory / "a1.hip", mtime=2.0)
            _write(directory / "a2.hip", mtime=3.0)
            path = au.next_slot_path(directory, ".hipnc")
            self.assertEqual(path.name, "a0.hipnc")
            self.assertFalse((directory / "a0.hip").exists())

    def test_bad_extension_refused(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ws.WorkError):
            au.next_slot_path(Path(tmp), ".exe")

    def test_scene_key_is_a_safe_folder_name(self):
        self.assertEqual(au.scene_key("Proj x", "seq010", "", "cfx"), "PROJ-X__SEQ010___" + "__CFX")
        self.assertNotIn("/", au.scene_key("a/b", "..", "c\\d", "t"))

    def test_root_is_local_appdata(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": "C:/Local"}):
            self.assertEqual(au.autosave_root(), Path("C:/Local/FLUX/houdini_autosave"))


class NewerAutosave(unittest.TestCase):
    def test_only_a_copy_newer_than_the_work_file(self):
        saves = [(Path("a1.hip"), 200.0), (Path("a0.hip"), 150.0), (Path("a2.hip"), 50.0)]
        self.assertEqual(au.newer_autosave(saves, 100.0), Path("a1.hip"))
        self.assertIsNone(au.newer_autosave(saves, 200.0))
        self.assertIsNone(au.newer_autosave(saves, 199.0))  # within the tolerance
        self.assertIsNone(au.newer_autosave([], 100.0))
        self.assertIsNone(au.newer_autosave(saves, None))


class Interval(unittest.TestCase):
    def test_default_zero_and_clamp(self):
        env = {k: v for k, v in os.environ.items() if k != au.ENV_MINUTES}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(au.interval_minutes(), 5)
        for raw, want in (("10", 10), ("0", 0), ("999", au.MAX_MINUTES), ("-3", 0), ("abc", 5), ("", 5)):
            with mock.patch.dict(os.environ, {au.ENV_MINUTES: raw}):
                self.assertEqual(au.interval_minutes(), want, raw)


class Recovery(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self.root = tmp / "local" / "houdini_autosave"
        self.folder = tmp / "share" / "work"
        self.ref = {"project": "PROJ", "seq": "seq010", "shot": "sh020", "task": "cfx"}
        for number in (1, 2):  # w001, w002 committed
            r = ws.reserve_version(self.folder, WorkRef(**self.ref), author="a", ext=".hipnc")
            Path(r["scene"]).write_bytes(b"work %d" % number)
            ws.commit_version(self.folder, r["version"])
        self.w2 = Path(ws.latest_ok(self.folder)["scene"])
        os.utime(self.w2, (1000.0, 1000.0))
        self.dir = au.autosave_dir(self.root, **self.ref)

    def test_no_autosave_no_candidate(self):
        self.assertIsNone(au.candidate(self.root, self.folder, WorkRef(**self.ref)))

    def test_older_autosave_not_proposed(self):
        _write(self.dir / "a0.hipnc", mtime=900.0)
        self.assertIsNone(au.candidate(self.root, self.folder, WorkRef(**self.ref)))
        with self.assertRaises(ws.WorkError):
            au.recover(self.root, self.folder, WorkRef(**self.ref))

    def test_newer_autosave_becomes_next_version(self):
        _write(self.dir / "a0.hipnc", b"old copy", mtime=1100.0)
        _write(self.dir / "a1.hipnc", b"crash copy", mtime=1200.0)
        found = au.candidate(self.root, self.folder, WorkRef(**self.ref))
        self.assertEqual(Path(found["path"]).name, "a1.hipnc")
        self.assertEqual(found["based_on"], "w002")
        done = au.recover(self.root, self.folder, WorkRef(**self.ref), author="adam", host="pc")
        self.assertEqual(done["version"], "w003")
        self.assertEqual(Path(done["scene"]).read_bytes(), b"crash copy")
        self.assertEqual(self.w2.read_bytes(), b"work 2")  # never overwritten
        latest = ws.latest_ok(self.folder)
        self.assertEqual((latest["version"], latest["based_on"]), ("w003", "w002"))
        self.assertTrue((self.dir / "a1.hipnc").exists())  # copy kept

    def test_after_recovery_nothing_is_proposed_again(self):
        _write(self.dir / "a0.hipnc", b"crash copy", mtime=1200.0)
        au.recover(self.root, self.folder, WorkRef(**self.ref))
        self.assertIsNone(au.candidate(self.root, self.folder, WorkRef(**self.ref)))


if __name__ == "__main__":
    unittest.main()

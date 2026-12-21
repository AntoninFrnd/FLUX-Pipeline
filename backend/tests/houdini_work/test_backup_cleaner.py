"""Cleaner of the Houdini backups through the door: the pipeline index of features.system is plugged in."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.houdini_work import api as bc
from features.system import api as system_api

DAY = 86400.0
NOW = 2_000_000_000.0


def _touch(path: Path, age_days: float, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    t = NOW - age_days * DAY
    os.utime(path, (t, t))
    return path


class BackupCleanerTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.project = base / "PROJ"
        self.root = base / "autosave"
        self.task = self.project / "shot" / "seq010" / "sh010" / "fx" / "work" / "houdini" / "fx"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _scan(self, days: int = 14) -> dict:
        return bc.scan_backups(self.project, "PROJ", days=days, now=NOW, root=self.root)

    def _names(self, scan: dict) -> set[str]:
        return {i["name"] for i in scan["items"]}

    def test_apply_deletes_validated_ids_and_journals(self) -> None:
        old = _touch(self.task / "backup" / "w003_bak1.hip", 40, b"abc")
        _touch(self.task / "backup" / "w003_bak2.hip", 30)
        newest = _touch(self.task / "backup" / "w003_bak3.hip", 20)
        auto_old = _touch(self.root / "PROJ__SEQ010__SH010__FX" / "a0.hip", 30)
        _touch(self.root / "PROJ__SEQ010__SH010__FX" / "a1.hip", 1)
        scan = self._scan()
        ids = [i["id"] for i in scan["items"] if i["name"] in ("w003_bak1.hip", "a0.hip")]
        res = bc.delete_backups(self.project, "PROJ", ids + ["p|" + newest.relative_to(self.project).as_posix()],
                       days=14, now=NOW, root=self.root)
        self.assertEqual(res["deleted"], 2)
        self.assertEqual(res["freed"], 4)
        self.assertEqual(len(res["errors"]), 1)                # the newest: not in the scan
        self.assertFalse(old.exists())
        self.assertFalse(auto_old.exists())
        self.assertTrue(newest.exists())
        self.assertTrue((self.task / "backup" / "w003_bak2.hip").exists())   # not picked
        journal = self.project / ".flux_cleanup" / "houdini_backups" / f"{res['journal']}.json"
        data = json.loads(journal.read_text(encoding="utf-8"))
        self.assertEqual(len(data["deleted"]), 2)

    def _index(self) -> None:
        system_api.write_pipeline_index(self.project, system_api.build_pipeline_index(self.project, "adam"))

    def _old_pair(self, task: Path) -> None:
        _touch(task / "backup" / "w003_bak1.hip", 40)
        _touch(task / "backup" / "w003_bak2.hip", 30)

    def _rel_old(self, task: Path) -> str:
        return (task / "backup" / "w003_bak1.hip").relative_to(self.project).as_posix()

    def test_index_finds_task_dirs_without_walking(self) -> None:
        self._old_pair(self.task)
        self._old_pair(self.project / ".flux_cleanup" / "work" / "houdini" / "OLD")   # skipped
        self._index()
        with mock.patch("os.walk", side_effect=AssertionError("walked")):
            self.assertEqual([i["path"] for i in self._scan()["items"]], [self._rel_old(self.task)])

    def test_missing_or_corrupt_index_walks(self) -> None:
        self._old_pair(self.task)
        self.assertEqual(self._names(self._scan()), {"w003_bak1.hip"})
        system_api.pipeline_index_path(self.project).parent.mkdir(parents=True, exist_ok=True)
        system_api.pipeline_index_path(self.project).write_text("{broken", encoding="utf-8")
        self.assertEqual(self._names(self._scan()), {"w003_bak1.hip"})

    def test_stale_index_never_decides_a_deletion(self) -> None:
        self._old_pair(self.task)
        self._index()
        later = self.task.parent / "LATER"                    # created after the scan
        self._old_pair(later)
        self.assertEqual(len(self._scan()["items"]), 1)       # listing: index only
        res = bc.delete_backups(self.project, "PROJ", ["p|" + self._rel_old(later)],
                       days=14, now=NOW, root=self.root)
        self.assertEqual(res["deleted"], 1)                   # apply reads the live disk
        self.assertTrue((later / "backup" / "w003_bak2.hip").exists())

    def test_index_cannot_point_outside_the_project(self) -> None:
        self._old_pair(self.project.parent / "OTHER" / "work" / "houdini" / "fx")
        self.project.mkdir()
        index = system_api.build_pipeline_index(self.project, "adam")
        index["dirs"] = ["../OTHER/work/houdini/FX"]
        system_api.write_pipeline_index(self.project, index)
        self.assertEqual(self._scan()["items"], [])

if __name__ == "__main__":
    unittest.main()

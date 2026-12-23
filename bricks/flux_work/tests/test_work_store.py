# FLUX Work (ADR 0051, ADR 0090): wNNN scenes taken by an atomic create (never reused, never overwritten), extension
# from the license, commit once the scene is on disk, template copied into w000, a scene identified by its manifest,
# indicative lock with takeover, divergence when the newest version is not the loaded one.

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path

from flux_work import WorkRef
from flux_work.infrastructure import work_store as ws

CFX = WorkRef(project="PROJ", task="cfx", seq="seq010", shot="sh020")


def _hip(folder: Path, version: str, body: bytes = b"HouNC scene", ext: str = ".hipnc") -> Path:
    path = folder / f"{version}{ext}"
    path.write_bytes(body)
    return path


class Versions(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "work"

    def _save(self, **kw):
        res = ws.reserve_version(self.folder, CFX, author="adam", host="PC1", **kw)
        _hip(self.folder, res["version"], kw.get("comment", "x").encode())
        return ws.commit_version(self.folder, res["version"])

    def test_numbers_follow_and_template_is_w000(self):
        tpl = ws.reserve_version(self.folder, CFX, author="flux", template=True)
        self.assertEqual(tpl["version"], "w000")
        _hip(self.folder, "w000")
        ws.commit_version(self.folder, "w000")
        self.assertEqual(self._save(comment="a")["version"], "w001")
        self.assertEqual(self._save(comment="b")["version"], "w002")
        with self.assertRaises(ws.WorkError):
            ws.reserve_version(self.folder, CFX, author="flux", template=True)
        self.assertEqual([v["version"] for v in ws.list_versions(self.folder)], ["w000", "w001", "w002"])

    def test_a_maya_scene_is_versioned_like_a_houdini_one(self):
        rig = WorkRef(project="PROJ", task="rig", software="maya", type="char", name="utah")
        reserved = ws.reserve_version(self.folder, rig, author="adam")
        self.assertTrue(reserved["scene"].endswith("/w001.ma"))
        _hip(self.folder, "w001", ext=".ma")
        ws.commit_version(self.folder, "w001")

        found = ws.identify(self.folder / "w001.ma")
        self.assertEqual(
            (found["software"], found["type"], found["name"], found["task"]), ("maya", "char", "utah", "rig")
        )
        with self.assertRaises(ws.WorkError):
            ws.reserve_version(self.folder, rig, author="adam", ext=".hip")
        with self.assertRaises(ws.WorkError):
            ws.reserve_version(self.folder, replace(rig, software="blender"), author="adam")

    def test_concurrent_reservations_never_share_a_number(self):
        got, lock = [], threading.Lock()

        def take():
            v = ws.reserve_version(self.folder, CFX, author="a", host="h")["version"]
            with lock:
                got.append(v)

        threads = [threading.Thread(target=take) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(set(got)), 12)

    def test_reservation_is_writing_until_commit(self):
        res = ws.reserve_version(
            self.folder, CFX, author="adam", host="PC1", based_on="w000", comment="first", license="Commercial"
        )
        self.assertEqual(res["state"], "writing")
        self.assertTrue(res["scene"].endswith("/w001.hip"))
        self.assertIsNone(ws.latest_ok(self.folder))
        with self.assertRaises(ws.WorkError):  # no scene yet
            ws.commit_version(self.folder, "w001")
        _hip(self.folder, "w001", ext=".hip")
        done = ws.commit_version(self.folder, "w001")
        self.assertEqual((done["state"], done["based_on"], done["file"]), ("ok", "w000", "w001.hip"))
        self.assertNotIn("hash", done)
        self.assertTrue(ws.list_versions(self.folder)[0]["scene"].endswith("/w001.hip"))
        with self.assertRaises(ws.WorkError):  # committed twice
            ws.commit_version(self.folder, "w001")

    def test_render_blocks_are_kept_in_the_manifest(self):
        ws.reserve_version(self.folder, CFX, author="adam")
        _hip(self.folder, "w001")
        blocks = [{"block": "shot001", "shot": "sh010", "range": [1001, 1040]}]
        ws.commit_version(self.folder, "w001", render_blocks=blocks)
        self.assertEqual(ws.list_versions(self.folder)[0]["render_blocks"], blocks)

    def test_extension_follows_the_license(self):
        self.assertEqual(ws.hip_ext_for_license("Commercial"), ".hip")
        self.assertEqual(ws.hip_ext_for_license("licenseCategoryType.Indie"), ".hiplc")
        for other in ("Education", "Apprentice", ""):
            self.assertEqual(ws.hip_ext_for_license(other), ".hipnc")
        self.assertTrue(
            ws.reserve_version(self.folder, CFX, author="a", license="Education")["scene"].endswith(".hipnc")
        )
        self.assertTrue(ws.reserve_version(self.folder, CFX, author="a", ext=".HIPLC")["scene"].endswith(".hiplc"))
        with self.assertRaises(ws.WorkError):
            ws.reserve_version(self.folder, CFX, author="a", ext=".cpio")

    def test_abort_drops_a_failed_save_but_never_an_ok_version(self):
        self._save()
        ws.reserve_version(self.folder, CFX, author="adam", host="PC1")
        _hip(self.folder, "w002", b"half")
        self.assertTrue(ws.abort_version(self.folder, "w002"))
        self.assertFalse((self.folder / "w002.json").exists())
        self.assertFalse((self.folder / "w002.hipnc").exists())
        self.assertFalse(ws.abort_version(self.folder, "w001"))
        self.assertTrue((self.folder / "w001.hipnc").exists())

    def test_crashed_reservation_is_stale_and_its_number_is_not_reused(self):
        ws.reserve_version(self.folder, CFX, author="adam", host="PC1")
        old = time.time() - ws.STALE_WRITING_S - 5
        os.utime(self.folder / "w001.json", (old, old))
        self.assertTrue(ws.list_versions(self.folder)[0]["stale"])
        self.assertEqual(ws.reserve_version(self.folder, CFX, author="b", host="PC2")["version"], "w002")

    def test_unreadable_manifest_is_listed_not_fatal(self):
        self.folder.mkdir(parents=True)
        (self.folder / "w001.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(ws.list_versions(self.folder)[0]["state"], "unreadable")
        self.assertIsNone(ws.latest_ok(self.folder))


class LockAndStatus(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.folder = Path(self._tmp.name) / "work"

    def test_lock_is_indicative_with_traced_takeover(self):
        self.assertTrue(ws.take_lock(self.folder, author="adam", host="PC1")["ok"])
        self.assertTrue(ws.take_lock(self.folder, author="adam", host="PC1")["ok"])  # same holder
        busy = ws.take_lock(self.folder, author="tom", host="PC2")
        self.assertFalse(busy["ok"])
        self.assertEqual(busy["lock"]["author"], "adam")
        taken = ws.take_lock(self.folder, author="tom", host="PC2", force=True)
        self.assertEqual(taken["lock"]["taken_from"]["author"], "adam")
        self.assertFalse(ws.release_lock(self.folder, author="adam", host="PC1"))  # old holder
        self.assertTrue(ws.release_lock(self.folder, author="tom", host="PC2"))
        self.assertIsNone(ws.read_lock(self.folder))

    def test_status_read_only_and_divergence(self):
        for _ in range(2):
            r = ws.reserve_version(self.folder, CFX, author="adam", host="PC1")
            _hip(self.folder, r["version"])
            ws.commit_version(self.folder, r["version"])
        ws.take_lock(self.folder, author="adam", host="PC1")
        st = ws.task_status(self.folder, based_on="w001", author="tom", host="PC2")
        self.assertEqual(st["latest"], "w002")
        self.assertTrue(st["diverged"])
        self.assertTrue(st["read_only"])
        mine = ws.task_status(self.folder, based_on="w002", author="adam", host="PC1")
        self.assertFalse(mine["diverged"])
        self.assertFalse(mine["read_only"])
        self.assertFalse(mine["has_template"])


class StartAndIdentify(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.project = root / "PROJ"
        self.project.mkdir()
        self.folder = self.project / "work"
        self.bundled = root / "bundled"
        self.bundled.mkdir()
        (self.bundled / "render.hip").write_bytes(b"render template")
        (self.bundled / "default_sop.hip").write_bytes(b"sop template")

    def _start(self, task="cfx"):
        return ws.start_work(
            self.folder,
            self.project,
            self.bundled,
            replace(CFX, task=task),
            author="adam",
            host="PC1",
        )

    def test_templates_by_task_then_network_then_project(self):
        self.assertEqual(ws.template_hip(self.project, "render", self.bundled), (self.bundled / "render.hip", "flux"))
        self.assertEqual(ws.template_hip(self.project, "cfx", self.bundled), (self.bundled / "default_sop.hip", "flux"))
        self.assertEqual(ws.template_hip(self.project, "light", self.bundled), (None, ""))  # no default_lop here
        own = self.project / "template" / "houdini_work" / "cfx.hipnc"
        own.parent.mkdir(parents=True)
        own.write_bytes(b"own")
        self.assertEqual(ws.template_hip(self.project, "cfx", self.bundled), (own, "project"))

    def test_first_start_copies_the_template_into_w000_once(self):
        got = self._start()
        self.assertEqual((got["version"], got["created_template"]), ("w000", True))
        self.assertEqual(Path(got["scene"]).read_bytes(), b"sop template")
        manifest = json.loads((self.folder / "w000.json").read_text(encoding="utf-8"))
        self.assertEqual(
            (manifest["state"], manifest["project"], manifest["task"], manifest["category"]),
            ("ok", "PROJ", "cfx", "Sop"),
        )
        again = self._start()
        self.assertEqual((again["version"], again["created_template"]), ("w000", False))
        # A saved version wins over the template.
        r = ws.reserve_version(self.folder, CFX, author="adam", license="Commercial")
        _hip(self.folder, r["version"], ext=".hip")
        ws.commit_version(self.folder, r["version"])
        self.assertTrue(self._start()["scene"].endswith("/w001.hip"))

    def test_start_without_template_is_refused(self):
        with self.assertRaises(ws.WorkError):
            self._start("light")
        self.assertEqual(ws.list_versions(self.folder), [])

    def test_identify_reads_the_manifest_next_to_the_scene(self):
        hip = Path(self._start()["scene"])
        got = ws.identify(hip)
        self.assertEqual(
            (got["project"], got["seq"], got["shot"], got["task"], got["version"]),
            ("PROJ", "seq010", "sh020", "cfx", "w000"),
        )
        self.assertIsNone(ws.identify(self.project / "free_scene.hip"))
        self.assertIsNone(ws.identify(self.folder / "w009.hip"))  # no manifest
        self.assertIsNone(ws.identify(self.folder / "w000.json"))


if __name__ == "__main__":
    unittest.main()

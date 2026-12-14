# test_ref_versions.py - /ref versions come from the folder's modif log (retake 10).
# Published media are read from {task}/{variant}/last/ and vNNN/ (ADR 0097).

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from features.production.api import ref_media as production_ref_media
from tests.repository._backend import setUpModule, tearDownModule  # noqa: F401


class RefVersions(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.rel = "shots/010/0020/anim"

    def tearDown(self):
        self._tmp.cleanup()

    def test_single_deposit_is_the_latest_and_logged(self):
        production_ref_media().deposit(self.root, self.rel, "playblast_A.mp4", b"a", "TOM")
        rows = production_ref_media().versions(self.root, self.rel)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["version"], row["file"], row["user"], row["source_name"]),
                         ("v001", "v001.mp4", "TOM", "playblast_A.mp4"))
        self.assertTrue(row["latest"] and row["available"] and row["playable"] and row["logged"])

    def test_versions_newest_first_with_formats(self):
        production_ref_media().deposit(self.root, self.rel, "a.mp4", b"1", "TOM")
        production_ref_media().deposit(self.root, self.rel, "b.mov", b"2", "ADAM")
        production_ref_media().deposit(self.root, self.rel, "c.png", b"3", "TOM")
        rows = production_ref_media().versions(self.root, self.rel)
        self.assertEqual([r["version"] for r in rows], ["v003", "v002", "v001"])
        self.assertEqual([r["latest"] for r in rows], [True, False, False])
        self.assertFalse(rows[1]["playable"])            # mov: Keyframe, not the browser
        self.assertEqual(rows[0]["kind"], "image")

    def test_deleted_version_stays_listed_as_unavailable(self):
        production_ref_media().deposit(self.root, self.rel, "a.mp4", b"1", "TOM")
        production_ref_media().deposit(self.root, self.rel, "b.mp4", b"2", "TOM")
        (self.root / self.rel / "ref" / "v002.mp4").unlink()
        rows = production_ref_media().versions(self.root, self.rel)
        self.assertFalse(rows[0]["available"])
        self.assertFalse(rows[0]["latest"])
        self.assertTrue(rows[1]["latest"])                 # newest file still on disk

    def test_unlogged_files_are_flagged(self):
        ref_dir = self.root / self.rel / "ref"
        ref_dir.mkdir(parents=True)
        (ref_dir / "v001.mp4").write_bytes(b"old")
        (ref_dir / "last.mp4").write_bytes(b"old")
        rows = production_ref_media().versions(self.root, self.rel)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0]["logged"])

    def test_empty_zone(self):
        self.assertEqual(production_ref_media().versions(self.root, self.rel), [])

    def _publish(self, variant: str, base: str, ext: str, versions: tuple[int, ...]) -> Path:
        root = self.root / variant
        for n in versions:
            (root / f"v{n:03d}").mkdir(parents=True, exist_ok=True)
            (root / f"v{n:03d}" / f"{base}_v{n:03d}{ext}").write_bytes(b"x")
        (root / "last").mkdir(parents=True, exist_ok=True)
        (root / "last" / f"{base}_last{ext}").write_bytes(b"x")
        return root

    def test_shot_previews_follow_step_order(self):
        production_ref_media().deposit(self.root, "shots/010/0020/layout", "l.mp4", b"l", "TOM")
        production_ref_media().deposit(self.root, "shots/010/0020/anim", "a.mp4", b"a", "TOM")
        media = production_ref_media().shot_previews(self.root, "010", "0020", ["storyboard", "layout", "anim", "ANIM"])
        self.assertEqual([m["step"] for m in media], ["layout", "anim"])
        self.assertEqual(media[1]["version"], "v001")
        self.assertTrue(Path(media[1]["abs_path"]).is_file())
        self.assertEqual(media[1]["source"], "ref")

    def test_shot_previews_fall_back_to_published_media(self):
        base = "p_sq010_sh0020_anim_capture_main"
        variant = self._publish("shots/010/0020/anim/capture/main", base, ".png", (1, 2))
        (variant / "last" / "p_sq010_sh0020_anim_capture_main_last.ma").write_bytes(b"x")
        media = production_ref_media().shot_previews(self.root, "010", "0020", ["anim"])
        self.assertEqual(len(media), 1)
        m = media[0]
        self.assertEqual((m["source"], m["rel_path"], m["file"], m["version"], m["version_count"], m["kind"]),
                         ("publish", "shots/010/0020/anim/capture/main", f"last/{base}_last.png", "v002", 2, "image"))
        self.assertEqual(m["version_file"], f"v002/{base}_v002.png")
        self.assertEqual(production_ref_media().resolve_publish_file(self.root, m["rel_path"], m["file"]),
                         (variant / "last" / f"{base}_last.png").resolve())

    def test_ref_drop_wins_over_publish(self):
        self._publish("shots/010/0020/anim/blocking/main", "a", ".mp4", (1,))
        production_ref_media().deposit(self.root, "shots/010/0020/anim", "a.png", b"a", "TOM")
        media = production_ref_media().shot_previews(self.root, "010", "0020", ["anim"])
        self.assertEqual(media[0]["source"], "ref")

    def test_both_origins_returned_with_versions(self):
        self._publish("shots/010/0020/anim/blocking/main", "a", ".mp4", (1, 2))
        production_ref_media().deposit(self.root, "shots/010/0020/anim", "a.png", b"a", "TOM")
        production_ref_media().deposit(self.root, "shots/010/0020/anim", "b.png", b"b", "TOM")
        media = production_ref_media().shot_previews(self.root, "010", "0020", ["anim"])
        self.assertEqual([m["source"] for m in media], ["ref", "publish"])
        self.assertEqual([v["version"] for v in media[0]["versions"]], ["v002", "v001"])
        self.assertEqual(media[0]["versions"][1]["file"], "v001.png")
        self.assertEqual([v["file"] for v in media[1]["versions"]], ["v002/a_v002.mp4", "v001/a_v001.mp4"])
        # A chosen version streams for both origins.
        rel = media[0]["rel_path"]
        self.assertTrue(production_ref_media().resolve_file(self.root, rel, "v001.png").is_file())
        self.assertTrue(production_ref_media().resolve_publish_file(self.root, media[1]["rel_path"], "v001/a_v001.mp4").is_file())

    def test_delete_version_repoints_last(self):
        for n in ("a.mp4", "b.mp4", "c.mp4"):
            production_ref_media().deposit(self.root, self.rel, n, n.encode(), "TOM")
        ref_dir = self.root / self.rel / "ref"
        r = production_ref_media().delete_version(self.root, self.rel, "v003.mp4")
        self.assertEqual((r["deleted"], r["last"]), ("v003.mp4", "last.mp4"))
        self.assertFalse((ref_dir / "v003.mp4").exists())
        self.assertEqual((ref_dir / "last.mp4").read_bytes(), b"b.mp4")      # newest remaining
        production_ref_media().delete_version(self.root, self.rel, "v001.mp4")
        production_ref_media().delete_version(self.root, self.rel, "v002.mp4")
        self.assertEqual(list(ref_dir.glob("last.*")), [])                   # none left: cleared
        self.assertIsNone(production_ref_media().latest(self.root, self.rel))

    def test_delete_refuses_last_and_escapes(self):
        production_ref_media().deposit(self.root, self.rel, "a.mp4", b"a", "TOM")
        for name in ("last.mp4", "../v001.mp4", "v001.exe", ""):
            with self.assertRaises(ValueError):
                production_ref_media().delete_version(self.root, self.rel, name)
        with self.assertRaises(ValueError):
            production_ref_media().delete_version(self.root, "../..", "v001.mp4")
        with self.assertRaises(FileNotFoundError):
            production_ref_media().delete_version(self.root, self.rel, "v009.mp4")
        self.assertTrue((self.root / self.rel / "ref" / "v001.mp4").exists())

    def test_restore_version_becomes_last(self):
        production_ref_media().deposit(self.root, self.rel, "a.mp4", b"first", "TOM")
        production_ref_media().deposit(self.root, self.rel, "b.mp4", b"second", "TOM")
        r = production_ref_media().restore_version(self.root, self.rel, "v001.mp4", "ADAM")
        self.assertEqual(r["version"], "v003")
        self.assertEqual((self.root / self.rel / "ref" / "last.mp4").read_bytes(), b"first")
        self.assertEqual(production_ref_media().versions(self.root, self.rel)[0]["source_name"], "v001.mp4")

    def test_publish_stream_refuses_other_files(self):
        variant = self._publish("v", "scene", ".ma", (1,))
        self._publish("v", "img", ".png", (1,))
        for rel, name in (("v", "last/scene_last.ma"), ("..", "last/x_last.png"), ("v", "../last/img_last.png"),
                          ("v", "img_last.png"), ("v", "v002/img_v001.png"), ("v", "other/img_last.png")):
            with self.assertRaises(ValueError, msg=name):
                production_ref_media().resolve_publish_file(self.root, rel, name)
        self.assertTrue(production_ref_media().resolve_publish_file(self.root, "v", "v001/img_v001.png").is_file())


if __name__ == "__main__":
    unittest.main()

"""Export of the Timeline auto edit (media + otio + edl + mov), over in-memory ports."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_production.services import montage as montage_export
from flux_production.services.ref_media import RefMedia


class NoTokens:
    def load(self, project_path):
        return {}


class MemoryLog:
    def __init__(self):
        self.entries = {}

    def append(self, folder, name, version, modification, user):
        self.entries.setdefault(str(folder), []).insert(
            0, {"name": name, "version": version, "modification": modification, "user": user}
        )
        return True

    def read(self, folder):
        return list(self.entries.get(str(folder), []))


class MontageExport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "PROJ"
        self.dest = Path(self._tmp.name) / "OUT"
        self.dest.mkdir()
        pub = self.root / "shots/001/0010/anim/capture/main"
        (pub / "v001").mkdir(parents=True)
        (pub / "last").mkdir()
        (pub / "v001" / "a_v001.png").write_bytes(b"png")
        (pub / "last" / "a_last.png").write_bytes(b"png")
        self.media = RefMedia(NoTokens(), MemoryLog(), lambda project, rel: project / rel)
        self.media.deposit(self.root, "shots/001/0020/layout", "l.mp4", b"mp4", "ADAM")
        self.clips = [
            {
                "seq": "001",
                "shot": "0010",
                "frames": 48,
                "media": {
                    "step": "anim",
                    "label": "Animation",
                    "rel_path": "shots/001/0010/anim/capture/main",
                    "file": "last/a_last.png",
                    "source": "publish",
                },
            },
            {
                "seq": "001",
                "shot": "0020",
                "frames": 24,
                "media": {
                    "step": "layout",
                    "label": "Layout",
                    "rel_path": "shots/001/0020/layout",
                    "file": "last.mp4",
                    "source": "ref",
                },
            },
            {"seq": "001", "shot": "0030", "frames": 12, "media": None},
        ]

    def tearDown(self):
        self._tmp.cleanup()

    def test_folder_export_copies_media_and_writes_timelines(self):
        r = montage_export.export_montage(self.media, self.root, self.clips, 24, str(self.dest), "seq001", mov=False)
        out = Path(r["dir"])
        self.assertEqual(
            sorted(p.name for p in (out / "media").iterdir()), ["0010_001_0010_anim.png", "0020_001_0020_layout.mp4"]
        )
        self.assertEqual((r["shots"], r["missing"], r["mov"]), (3, 1, None))
        otio = json.loads(Path(r["otio"]).read_text(encoding="utf-8"))
        kids = otio["tracks"]["children"][0]["children"]
        self.assertEqual([k["OTIO_SCHEMA"] for k in kids], ["Clip.2", "Clip.2", "Gap.1"])
        self.assertEqual(kids[0]["source_range"]["duration"]["value"], 48.0)
        edl = Path(r["edl"]).read_text(encoding="utf-8")
        self.assertIn("001  AX       V     C        00:00:00:00 00:00:02:00 01:00:00:00 01:00:02:00", edl)
        self.assertIn("002  AX       V     C        00:00:00:00 00:00:01:00 01:00:02:00 01:00:03:00", edl)

    def test_media_outside_the_project_is_refused_as_a_gap(self):
        clips = [
            {
                "seq": "S",
                "shot": "X",
                "frames": 10,
                "media": {"step": "anim", "rel_path": "..", "file": "last/a_last.png", "source": "publish"},
            }
        ]
        r = montage_export.export_montage(self.media, self.root, clips, 24, str(self.dest), "x", mov=False)
        self.assertEqual(r["missing"], 1)
        self.assertTrue(r["warnings"])

    def test_no_ffmpeg_still_exports_the_folder(self):
        with mock.patch.object(montage_export, "find_ffmpeg", return_value=None):
            r = montage_export.export_montage(self.media, self.root, self.clips, 24, str(self.dest), "m")
        self.assertIsNone(r["mov"])
        self.assertTrue(Path(r["edl"]).is_file())
        self.assertTrue(any("ffmpeg" in w for w in r["warnings"]))

    def test_bad_destination(self):
        with self.assertRaises(ValueError):
            montage_export.export_montage(self.media, self.root, self.clips, 24, str(self.dest / "nope"), "m")


if __name__ == "__main__":
    unittest.main()

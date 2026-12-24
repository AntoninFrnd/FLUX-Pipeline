# test_rendered_version.py - ADR 0017 for writers that render straight to disk (U3b):
# reserve vNNN, the writer fills it, LIVE is derived; failed renders are discarded.
# Houdini is faked: export_via_node writes the file the ROP would have cooked.

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dcc.houdini import houdini_export as hx
from core.tokens_store import save_tokens
from flux_naming.tokens import build_default_tokens
from core.publish_store.resolve import resolve_publish_path
from core.publish_store.publish_layout import (
    discard_rendered_version, finalize_rendered_version, live_version_label, reserve_layered_version, reserve_version,
)

_BASE = "proj_char_cecile_rig_rigging_main"


def _project(tmp: str) -> Path:
    proj = Path(tmp) / "proj"       # folder name == project token (ADR 0097)
    proj.mkdir()
    save_tokens(proj, build_default_tokens())
    return proj


def _fake_cook(frames=(1001, 1002)):
    """export_via_node stand-in: write what the ROP would write at output_path."""
    def cook(_node, ext, output_path, *_args, **_kwargs):
        out = Path(output_path)
        if "$F4" in out.name:
            for f in frames:
                (out.parent / out.name.replace("$F4", f"{f:04d}")).write_text(f"frame {f}")
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(f"cook {out.name}")
        return {"ok": True, "result": {"rop": "/out/rop1"}}
    return cook


class ReserveAndFinalize(unittest.TestCase):
    def test_reserve_skips_taken_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / "v001").mkdir()
            (dest / "v001" / f"{_BASE}_v001.abc").write_text("one")
            (dest / "v002").mkdir()                     # empty folder of a failed cook
            ver = reserve_version(dest, _BASE, ".abc")
            self.assertEqual(ver, 3)
            self.assertTrue((dest / "v003").is_dir())

    def test_a_layered_usd_version_folder_is_never_shared_between_formats(self):
        # A layered root vNNN/<base>.usd* has no version slot: a .usda publish after
        # a .usd one gets its own folder (reserve_version numbers per format).
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / "v001").mkdir()
            (dest / "v001" / f"{_BASE}.usd").write_text("one")
            self.assertEqual(reserve_version(dest, _BASE, ".usda"), 1)
            self.assertEqual(reserve_layered_version(dest, _BASE), 2)
            self.assertTrue((dest / "v002").is_dir())
            self.assertEqual(reserve_layered_version(dest, _BASE), 3)   # empty v002 is taken

    def test_finalize_missing_version_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            self.assertIsNone(finalize_rendered_version(dest, _BASE, ".abc", 1))
            (dest / "v001").mkdir()
            self.assertIsNone(finalize_rendered_version(dest, _BASE, ".exr", 1, is_sequence=True))

    def test_discard(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "null"
            (dest / "v001").mkdir(parents=True)
            (dest / "v001" / f"{_BASE}_v001.abc").write_text("partial")
            (dest / "keep.txt").write_text("other publish")
            seq = dest / "v002"
            seq.mkdir()
            (seq / f"{_BASE}_v002.0001.exr").write_text("x")
            discard_rendered_version(dest, _BASE, ".abc", 1)
            discard_rendered_version(dest, _BASE, ".exr", 2, is_sequence=True)
            self.assertFalse((dest / "v001").exists())   # emptied version folder removed
            self.assertFalse(seq.exists())
            self.assertTrue(dest.is_dir())  # not empty: kept

    def test_discard_of_a_first_publish_removes_the_empty_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "lookdev" / "main"
            ver = reserve_version(dest, _BASE, ".usda")
            discard_rendered_version(dest, _BASE, ".usda", ver, is_sequence=True)
            self.assertFalse(dest.exists())
            self.assertTrue(dest.parent.is_dir())  # the task folder stays


class HoudiniRop(unittest.TestCase):
    def _publish(self, proj, ext, **kw):
        with mock.patch.object(hx, "export_via_node", side_effect=_fake_cook()), \
                mock.patch("flux_actions.switch.portable_paths_enabled", return_value=False), \
                mock.patch("features.activity.api.log_publish"):
            return hx.publish_houdini_rop(proj, _BASE, ext, rop_node_path="/out/rop1",
                                          user="adam", **kw)

    def test_single_file_writes_version_then_copy_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = _project(tmp)
            dest = resolve_publish_path(proj, f"{_BASE}_live.abc")
            r1 = self._publish(proj, ".abc")
            r2 = self._publish(proj, ".abc")
            self.assertTrue(r2["ok"], r2)
            self.assertEqual((r1["version"], r2["version"]), (1, 2))
            self.assertEqual(Path(r2["path"]), dest / "live" / f"{_BASE}_live.abc")
            self.assertEqual((dest / "v001" / f"{_BASE}_v001.abc").read_text(), f"cook {_BASE}_v001.abc")
            self.assertEqual((dest / "live" / f"{_BASE}_live.abc").read_text(), f"cook {_BASE}_v002.abc")
            self.assertEqual(live_version_label(dest, _BASE, ".abc"), "v002")
            self.assertFalse((dest / "v003").exists())

    def test_the_vertex_cache_of_an_fbx_follows_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = _project(tmp)
            dest = resolve_publish_path(proj, f"{_BASE}_live.fbx")

            def cook(_node, _ext, output_path, *_args, **_kwargs):
                out = Path(output_path)
                out.write_text("fbx")
                out.with_suffix(".fpc").mkdir()
                (out.with_suffix(".fpc") / "body.mc").write_text("cache")
                return {"ok": True, "result": {"rop": None, "warnings": ["said"]}}

            with mock.patch.object(hx, "export_via_node", side_effect=cook), \
                    mock.patch("features.activity.api.log_publish"):
                res = hx.publish_houdini_rop(proj, _BASE, ".fbx", rop_node_path="/obj/geo1")

            self.assertTrue(res["ok"], res)
            self.assertEqual(res["warnings"], ["said"])
            self.assertTrue((dest / "live" / f"{_BASE}_v001.fpc" / "body.mc").is_file())

    def test_bgeo_sc_sequence_gets_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = _project(tmp)
            dest = resolve_publish_path(proj, f"{_BASE}_live.bgeo.sc")
            self._publish(proj, ".bgeo.sc", is_sequence=True, frame_range=(1001, 1002, 1))
            r2 = self._publish(proj, ".bgeo.sc", is_sequence=True, frame_range=(1001, 1002, 1))
            self.assertEqual(r2["version"], 2)
            seq = dest / "v002"
            self.assertTrue((seq / f"{_BASE}_v002.1001.bgeo.sc").is_file())
            link = json.loads((dest / "live" / f"{_BASE}_live.bgeo.sc.link").read_text())
            self.assertEqual(link["target"], "../v002/")
            self.assertEqual(link["pattern"], f"{_BASE}_v002.$F4.bgeo.sc")
            self.assertEqual(link["version"], "v002")

    def test_the_rop_keeps_the_output_from_job_and_its_frame_token(self) -> None:
        client = mock.Mock()
        client.run.return_value = {"ok": True, "result": "$JOB/assets/fx/v001"}
        output = Path("C:/proj/assets/fx/v001/smoke_v001.$F4.bgeo.sc")
        with mock.patch("flux_actions.switch.portable_paths_enabled", return_value=True), \
                mock.patch("dcc.houdini.houdini_export.set_rop_output") as set_output:
            hx._store_portable_path("/out/smoke", output, client)
        self.assertEqual(set_output.call_args.args, ("/out/smoke", "$JOB/assets/fx/v001/smoke_v001.$F4.bgeo.sc"))

    def test_failed_cook_leaves_no_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = _project(tmp)
            dest = resolve_publish_path(proj, f"{_BASE}_live.abc")

            def failing(_node, _ext, output_path, *_a, **_k):
                Path(output_path).write_text("partial")
                return {"ok": False, "error": "cook failed"}

            with mock.patch.object(hx, "export_via_node", side_effect=failing):
                res = hx.publish_houdini_rop(proj, _BASE, ".abc", rop_node_path="/out/rop1")
            self.assertFalse(res["ok"])
            # First publish failed: no version, and no empty variant folder left.
            self.assertFalse(dest.exists())

    def test_scene_publish_saves_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = _project(tmp)
            dest = resolve_publish_path(proj, f"{_BASE}_live.hip")

            def save(path, _ext):
                Path(path).write_text("hip")
                return {"ok": True, "path": str(path)}

            with mock.patch.object(hx, "export_scene", side_effect=save), \
                    mock.patch("features.activity.api.log_publish"):
                res = hx.publish_houdini_rop(proj, _BASE, ".hip", user="adam")
            self.assertTrue(res["ok"], res)
            self.assertTrue((dest / "v001" / f"{_BASE}_v001.hip").is_file())
            self.assertEqual(Path(res["path"]), dest / "live" / f"{_BASE}_live.hip")


if __name__ == "__main__":
    unittest.main()

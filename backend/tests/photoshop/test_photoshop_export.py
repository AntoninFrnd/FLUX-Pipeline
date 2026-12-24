# test_photoshop_export.py — Photoshop publish (V6 B6), no Photoshop needed.
#
# The format -> save-options mapping is pure and tested here; the COM save is
# isolated (_save_active_document) and mocked so the orchestration is verified
# without Photoshop or the library installed.

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from dcc.photoshop import photoshop_export as pe


class SaveOptionsMapping(unittest.TestCase):
    def test_known_formats(self):
        self.assertEqual(pe.save_options_for_ext(".psd")[0], "PhotoshopSaveOptions")
        self.assertEqual(pe.save_options_for_ext(".png")[0], "PNGSaveOptions")
        self.assertEqual(pe.save_options_for_ext(".jpg")[0], "JPEGSaveOptions")
        self.assertEqual(pe.save_options_for_ext(".tif")[0], "TiffSaveOptions")

    def test_extension_normalised(self):
        self.assertEqual(pe.save_options_for_ext("PNG")[0], "PNGSaveOptions")

    def test_options_merged(self):
        _, kwargs = pe.save_options_for_ext(".jpg", {"quality": 8})
        self.assertEqual(kwargs["quality"], 8)

    def test_unsupported_raises(self):
        with self.assertRaises(ValueError):
            pe.save_options_for_ext(".exr")

    def test_supported_list(self):
        exts = pe.supported_extensions()
        self.assertIn(".psd", exts)
        self.assertIn(".png", exts)


class PublishPhotoshop(unittest.TestCase):
    def _patches(self, save_result):
        return [
            mock.patch("core.paths.get_project_path", return_value=Path("/proj")),
            mock.patch("pathlib.Path.exists", return_value=True),
            mock.patch("core.publish_store.resolve.resolve_publish_path",
                       return_value=Path("/proj/dest")),
            mock.patch("pathlib.Path.mkdir"),
            mock.patch("core.publish_store.publish_layout.reserve_version", return_value=2),
            mock.patch("core.publish_store.publish_layout.finalize_rendered_version",
                       return_value=Path("/proj/dest/live/proj_char_hero_shading_texture_main_live.png")),
            mock.patch("core.publish_store.publish_layout.discard_rendered_version"),
            mock.patch("core.publish_store.publish_layout.rendered_problem", return_value=""),
            mock.patch("core.publish_store.publish_layout.last_problem", return_value=""),
            mock.patch("flux_naming.naming.get_base_name",
                       return_value="proj_char_hero_shading_texture_main"),
            mock.patch("features.activity.api.log_publish"),
            mock.patch("core.publish_store.modif_log.append_log"),
            mock.patch.object(pe, "_save_active_document", return_value=save_result),
        ]

    def test_publish_ok(self):
        ctx = self._patches({"ok": True, "version": "25.0"})
        for p in ctx:
            p.start()
        try:
            out = pe.publish_photoshop("proj", "proj_char_hero_shading_texture_main", ".png", {}, "d", "adam")
            saved_to = pe._save_active_document.call_args[0][0]
        finally:
            for p in ctx:
                p.stop()
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["path"], str(Path("/proj/dest/live/proj_char_hero_shading_texture_main_live.png")))
        self.assertEqual(out["version"], 2)
        # Photoshop saves the immutable version vNNN/, not live/ (ADR 0017, 0097)
        self.assertEqual(Path(saved_to), Path("/proj/dest/v002/proj_char_hero_shading_texture_main_v002.png"))

    def test_unsupported_format_fails_fast(self):
        with mock.patch("core.paths.get_project_path", return_value=Path("/proj")):
            out = pe.publish_photoshop("PROJ", "X", ".exr")
        self.assertFalse(out["ok"])

    def test_save_failure_propagates(self):
        ctx = self._patches({"ok": False, "error": "Photoshop not running"})
        for p in ctx:
            p.start()
        try:
            out = pe.publish_photoshop("PROJ", "X_TEX_HERO_null", ".png")
        finally:
            for p in ctx:
                p.stop()
        self.assertFalse(out["ok"])
        self.assertIn("not running", out["error"])


if __name__ == "__main__":
    unittest.main()

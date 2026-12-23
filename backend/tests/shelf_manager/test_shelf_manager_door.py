# Door of the Shelf Manager over the flux_shelves brick: what FLUX plugs in (config, Houdini driver, ZBrush driver,
# resources) reaches the engine, read at each call. The engine rules are tested in bricks/flux_shelves/tests.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.shelf_manager import api


class _Machine(unittest.TestCase):
    """A machine whose DCC prefs, staging folder and config live in a temp folder; no real Houdini reached."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.houdini_prefs = self.root / "houdini22.0"
        self.store: dict = {}
        patches = [
            mock.patch.dict(
                os.environ,
                {
                    "HOUDINI_USER_PREF_DIR": str(self.houdini_prefs),
                    "MAYA_APP_DIR": str(self.root / "maya"),
                    "PROGRAMFILES": str(self.root / "pf"),
                    "PROGRAMFILES(X86)": str(self.root / "pf86"),
                },
            ),
            mock.patch.object(api, "HDA_STAGING_DIR", self.root / "staging"),
            mock.patch("dcc.houdini.client.houdini_client.is_connected", return_value=False),
            mock.patch("core.dcc_instances.scan_instances", return_value=[]),
            mock.patch.object(api.config, "get", side_effect=self.store.get),
            mock.patch.object(api.config, "set", side_effect=self.store.__setitem__),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)


class HoudiniThroughTheDoor(_Machine):
    def test_shelf_installs_with_houdini_closed_and_hdas_come_later(self) -> None:
        ok, msg = api.install_shelf("Houdini", "22.0")
        self.assertTrue(ok, msg)
        self.assertTrue((self.houdini_prefs / "toolbar" / "Flux.shelf").is_file())
        self.assertIn("prochaine ouverture de Houdini", msg)
        self.assertTrue(api.is_shelf_installed("Houdini", "22.0"))
        self.assertFalse(api.is_hda_installed("22.0"))
        self.assertTrue(api.remove_shelf("Houdini", "22.0")[0])

    def test_staged_hdas_are_copied_to_the_otls_of_the_env(self) -> None:
        staging = self.root / "staging"
        staging.mkdir()
        for build in api.HDA_BUILDS:
            (staging / build.filename).write_bytes(b"x")
        ok, msg = api.install_hdas("22.0")
        self.assertTrue(ok, msg)
        self.assertTrue(api.is_hda_installed("22.0"))
        self.assertTrue(api.remove_hdas("22.0")[0])
        self.assertFalse(api.is_hda_installed("22.0"))

    def test_missing_types_are_built_through_the_houdini_driver(self) -> None:
        reply = {
            "ok": True,
            "result": {"home": str(self.houdini_prefs), "version": "22.0", "missing": ["flux_unreal_live.hda"]},
        }

        def build(module, func):
            return lambda path: Path(path).write_text(module) and {"ok": True}

        with (
            mock.patch("dcc.houdini.client.houdini_client.run", return_value=reply),
            mock.patch.object(api.dcc_api, "houdini_hda_builder", side_effect=build),
        ):
            result = api.ensure_hdas_in_session()
        self.assertTrue(result["built"], result)
        self.assertTrue((self.houdini_prefs / "otls" / "flux_unreal_live.hda").is_file())

    def test_stale_scan_lists_only_flux_files(self) -> None:
        otls = self.houdini_prefs / "otls"
        otls.mkdir(parents=True)
        (otls / "flux_old_name.hda").write_bytes(b"INDX Sop/flux_old_name")
        (otls / "artist.hda").write_bytes(b"INDX Sop/artist")
        items = api.stale_files("Houdini", "22.0")
        self.assertEqual([Path(i["path"]).name for i in items], ["flux_old_name.hda"])
        out = api.remove_stale_files("Houdini", "22.0", [str(otls / "flux_old_name.hda"), str(otls / "artist.hda")])
        self.assertEqual(len(out["removed"]), 1)
        self.assertEqual(out["skipped"], [str(otls / "artist.hda")])


class MayaThroughTheDoor(_Machine):
    def test_tool_selection_is_kept_in_the_config(self) -> None:
        self.assertEqual(api.get_shelf_tool_selection(), [t["id"] for t in api.list_tools()])
        ok, msg = api.install_flux_shelf("2025", ["flux_anim"])
        self.assertTrue(ok, msg)
        self.assertEqual(self.store["maya_shelf_tools"], ["flux_anim"])
        self.assertEqual(api.get_installed_versions("Maya"), ["2025"])
        self.assertTrue(api.is_shelf_installed("Maya", "2025"))
        self.assertEqual(api.reconcile_installed_dccs()["maya"], [])
        self.assertTrue(api.find_flux_maya_traces("2025"))
        self.assertTrue(api.remove_flux_maya_traces("2025"))


class ZBrushThroughTheDoor(_Machine):
    def test_ui_installs_in_the_data_dir_of_the_driver(self) -> None:
        data_dir = self.root / "Maxon ZBrush 2026_ABCD"
        (data_dir / "ZStartup").mkdir(parents=True)
        with (
            mock.patch.object(api.dcc_api, "zbrush_data_dirs", return_value=[data_dir]),
            mock.patch("dcc.zbrush.autostart.install", return_value={"success": True}),
        ):
            self.assertEqual(api.zbrush_versions(), ["2026"])
            ok, msg = api.install_shelf("ZBrush", "2026")
            self.assertTrue(ok, msg)
            self.assertIn("bridge FLUX", msg)
            self.assertTrue(api.zbrush_ui_is_installed("2026"))
            self.assertTrue(api.remove_zbrush_ui("2026")[0])

    def test_shipped_ui_exists(self) -> None:
        self.assertTrue((api.RESOURCES / "zbrush" / "flux_ui_zbrush.cfg").is_file())
        self.assertTrue((api.RESOURCES / "houdini" / "Flux.shelf").is_file())


if __name__ == "__main__":
    unittest.main()

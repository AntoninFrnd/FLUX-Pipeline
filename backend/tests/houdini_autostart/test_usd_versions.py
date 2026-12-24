"""The USD versions of a Houdini scene: the file beside it, and the resolver installed in the preferences.

What Houdini shows was checked in hython 22.0.474 (check_usd_versions.py, 2026-12-24).
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from dcc.houdini import autostart, usd_resolver


class _HipFile:
    def __init__(self, path: Path) -> None:
        self.scene = path
        self.is_new = False

    def path(self) -> str:
        return str(self.scene)

    def isNewFile(self) -> bool:
        return self.is_new


class SceneVersionsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.live = self.root / "model/live/hero_live.usda"
        self.version = self.root / "model/v001/hero_v001.usda"
        self.version.parent.mkdir(parents=True)
        self.version.write_text("#usda 1.0\n", encoding="utf-8")
        (self.root / "work/old").mkdir(parents=True)

        events = types.SimpleNamespace(AfterLoad="load", AfterClear="clear", AfterSave="save")
        self.hip_file = _HipFile(self.root / "work/scene_v001.hip")
        hou = types.SimpleNamespace(hipFile=self.hip_file, hipFileEventType=events, isUIAvailable=lambda: False)
        for patch in (
            mock.patch.dict(sys.modules, {"hou": hou}),
            mock.patch.dict(os.environ, {"FLUX_USD_PINS": ""}),
            mock.patch("builtins.print"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        sys.modules.pop("dcc.houdini.usd_versions", None)
        self.versions = importlib.import_module("dcc.houdini.usd_versions")
        self.pins_file = self.root / "work/scene_v001.hip.usd_versions.json"

    def save_as(self, name: str) -> Path:
        self.hip_file.scene = self.root / "work" / name
        self.versions._on_scene_event("save")
        return self.root / "work" / f"{name}.usd_versions.json"

    def test_paths_are_written_from_the_scene(self):
        self.versions.write_pins(self.pins_file, {self.live: self.version})
        written = json.loads(self.pins_file.read_text(encoding="utf-8"))
        self.assertEqual(written, {"pins": {"../model/live/hero_live.usda": "../model/v001/hero_v001.usda"}})
        self.assertEqual(self.versions.read_pins(self.pins_file), {self.live: self.version})

    def test_versions_follow_a_scene_saved_elsewhere(self):
        self.versions.write_pins(self.pins_file, {self.live: self.version})
        self.versions._on_scene_event("load")
        copy = self.save_as("old/scene_v002.hip")
        self.assertEqual(self.versions.read_pins(copy), {self.live: self.version})
        self.assertEqual(os.environ["FLUX_USD_PINS"], str(copy))

    def test_a_scene_does_not_take_the_versions_of_the_one_it_replaces(self):
        old = self.root / "work/scene_v002.hip.usd_versions.json"
        self.versions.write_pins(old, {self.live: self.version})
        self.save_as("scene_v002.hip")
        self.assertEqual(self.versions.read_pins(old), {})

    def test_a_scene_without_versions_writes_nothing(self):
        self.assertFalse(self.save_as("scene_v002.hip").exists())

    def test_a_new_scene_follows_live(self):
        self.versions.write_pins(self.pins_file, {self.live: self.version})
        self.versions._on_scene_event("load")
        self.hip_file.is_new = True
        self.versions._on_scene_event("clear")
        self.assertEqual(os.environ["FLUX_USD_PINS"], "")
        with self.assertRaises(ValueError):
            self.versions.freeze_scene()

    def test_an_unreadable_file_leaves_the_scene_on_live(self):
        for text in ("nothing", "[]", '{"pins": []}'):
            with self.subTest(text=text):
                self.pins_file.write_text(text, encoding="utf-8")
                self.versions._on_scene_event("load")
                self.assertEqual(os.environ["FLUX_USD_PINS"], "")


class InstallResolverTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.prefs = Path(folder.name) / "houdini22.0"

    def test_houdini_finds_the_installed_copy(self):
        self.assertTrue(usd_resolver.install_resolver(self.prefs))
        package = json.loads((self.prefs / "packages/flux_usd_resolver.json").read_text(encoding="utf-8"))
        plugins = package["env"][0]["PXR_PLUGINPATH_NAME"]
        self.assertEqual(plugins["method"], "prepend")
        installed = {file.name for file in Path(plugins["value"]).iterdir()}
        self.assertEqual(installed, {"flux_pins_resolver.dll", "plugInfo.json"})

    def test_a_houdini_it_was_not_compiled_for_gets_nothing(self):
        other = self.prefs.with_name("houdini21.0")
        self.assertFalse(usd_resolver.install_resolver(other))
        self.assertFalse(other.exists())

    def test_uninstall_leaves_nothing(self):
        usd_resolver.install_resolver(self.prefs)
        autostart._deploy_scripts(self.prefs / "scripts")
        autostart.purge_prefs_dir(self.prefs)
        self.assertEqual(list(self.prefs.rglob("*")), [])


if __name__ == "__main__":
    unittest.main()

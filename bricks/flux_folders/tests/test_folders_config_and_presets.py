"""flux_folders alone: project.json rules and store, template presets, relative path, locks, the CLI."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from flux_folders import Locks, ProjectConfigs, preset_library, relative_path
from flux_folders.core.project_schema import (
    fps_of,
    heal,
    sanitize_work_profiles,
    validate_project_config,
)
from flux_folders.infrastructure.standalone import SetupFolder
from flux_folders.services.project_config import create_exclusive
from flux_folders.ui.cli import main


class _Documents:
    def __init__(self):
        self.data = {}

    def get(self, collection, key):
        return self.data.get((collection, key))

    def set(self, collection, key, value):
        self.data[(collection, key)] = value
        return True


class ProjectSchemaTest(unittest.TestCase):
    def test_heal_keeps_values_and_fills_missing_keys(self):
        healed = heal({"project_id": "abc", "fps": 25, "usd": {"up_axis": "Z"}})
        self.assertEqual((healed["project_id"], healed["fps"]), ("abc", 25))
        self.assertEqual(healed["usd"], {"up_axis": "Z", "meters_per_unit": 1.0})
        self.assertEqual(validate_project_config(healed), [])

    def test_frame_rate_falls_back_on_malformed_values(self):
        self.assertEqual(fps_of({"fps": 23.976}), 23.976)
        for config in (None, {}, {"fps": 0}, {"fps": "25"}, {"fps": True}):
            self.assertEqual(fps_of(config), 24)

    def test_work_profiles_keep_only_well_formed_rows(self):
        rows = [{"id": "a", "name": "Anim", "prefs": {"x": 1, "bad": [1]}}, {"id": "a", "name": "dup"}, "junk"]
        self.assertEqual(sanitize_work_profiles(rows), [{"id": "a", "name": "Anim", "prefs": {"x": 1}}])


class ProjectConfigsTest(unittest.TestCase):
    def setUp(self):
        self.project = Path(tempfile.mkdtemp())
        self.created = []
        self.configs = ProjectConfigs(SetupFolder(), lambda: self.created.append(1))

    def test_ensure_creates_once_and_keeps_the_identity(self):
        first, warnings = self.configs.ensure(self.project)
        second, _ = self.configs.ensure(self.project)
        self.assertEqual(warnings, [])
        self.assertEqual(first["project_id"], second["project_id"])
        self.assertEqual(self.created, [1])
        self.assertFalse(create_exclusive(self.configs.path(self.project), {}))

    def test_a_corrupt_file_is_kept_aside(self):
        path = self.configs.path(self.project)
        path.parent.mkdir(parents=True)
        path.write_text("{not json", encoding="utf-8")
        _config, warnings = self.configs.ensure(self.project)
        self.assertTrue(any("illisible" in warning for warning in warnings))
        self.assertEqual(len(list(path.parent.glob("project.corrupt-*.json"))), 1)

    def test_a_file_held_by_another_program_keeps_its_identity(self):
        path = self.configs.path(self.project)
        self.configs.ensure(self.project)
        written = path.read_text(encoding="utf-8")

        with mock.patch("flux_runtime.json_files.read_shared_text", side_effect=PermissionError("held")):
            _config, warnings = self.configs.ensure(self.project)
            with self.assertRaises(OSError):
                self.configs.write_settings(self.project, {"fps": 25})

        self.assertIn("autre programme", warnings[0])
        self.assertEqual(path.read_text(encoding="utf-8"), written)
        self.assertEqual(list(path.parent.glob("project.corrupt-*.json")), [])

    def test_the_oldest_conflict_copy_wins(self):
        config, _ = self.configs.ensure(self.project)
        copy = self.configs.path(self.project).with_name("project-PC.json")
        copy.write_text(json.dumps({"project_id": "older", "created_at": "2000-01-01"}), encoding="utf-8")
        healed, warnings = self.configs.ensure(self.project)
        self.assertNotEqual(config["project_id"], "older")
        self.assertEqual(healed["project_id"], "older")
        self.assertTrue(any("conflit" in warning for warning in warnings))

    def test_settings_never_touch_the_identity_and_are_validated(self):
        config, _ = self.configs.ensure(self.project)
        merged = self.configs.write_settings(self.project, {"project_id": "x", "fps": 30})
        self.assertEqual((merged["project_id"], merged["fps"]), (config["project_id"], 30))
        with self.assertRaises(ValueError):
            self.configs.write_settings(self.project, {"fps": -1})

    def test_work_profiles_and_painter_presets_round_trip(self):
        self.configs.write_work_profiles(self.project, [{"id": "p", "name": "Lay"}])
        self.configs.set_painter_presets(self.project, ["BEAUTY", " "])
        self.assertEqual(self.configs.work_profiles(self.project), [{"id": "p", "name": "Lay", "prefs": {}}])
        self.assertEqual(self.configs.read(self.project)["texturing"], {"painter_presets": ["BEAUTY"]})


class PresetLibraryTest(unittest.TestCase):
    def setUp(self):
        self.project = Path(tempfile.mkdtemp())
        self.source = self.project / "src" / "layout.hip"
        self.source.parent.mkdir()
        self.source.write_text("scene", encoding="utf-8")

    def test_slot_link_drop_and_remove(self):
        preset_id = preset_library.add_preset_slot(self.project)["preset"]["id"]
        self.assertTrue(preset_library.link_preset(self.project, preset_id, self.source)["ok"])
        dropped = [preset_library.drop_preset(self.project, preset_id, "src")["name"] for _ in range(2)]
        self.assertEqual(dropped, ["layout_001.hip", "layout_002.hip"])
        self.assertFalse(preset_library.drop_preset(self.project, preset_id, "../..")["ok"])
        self.assertTrue(Path(preset_library.prepare_new_scene(self.project, preset_id)["path"]).is_file())
        self.assertEqual(preset_library.remove_preset_slot(self.project, preset_id)["presets"], [])

    def test_a_corrupt_registry_reads_empty(self):
        registry = self.project / "template" / "presets.json"
        registry.parent.mkdir()
        registry.write_text("[]", encoding="utf-8")
        self.assertEqual(preset_library.list_presets(self.project), [])

    def test_a_registry_that_could_not_be_read_is_not_written_over(self):
        registry = self.project / "template" / "presets.json"
        registry.parent.mkdir()
        registry.write_text('{"presets": [{"id": "preset_1"', encoding="utf-8")

        self.assertFalse(preset_library.add_preset_slot(self.project)["ok"])
        self.assertEqual(registry.read_text(encoding="utf-8"), '{"presets": [{"id": "preset_1"')


class RelativePathAndLocksTest(unittest.TestCase):
    def test_relative_path_uses_the_scene_variables(self):
        tokens = {"seq": {"010": None}, "shot": {"010/0020": {}}}
        rel = relative_path(tokens, "demo", "shots/010/0020/fx/010_0020_fx.hip")
        self.assertEqual(rel, "$FLUX/DOSSIER_PROJETS/$PROD/shots/$SEQ/$SHOT/fx/${SEQ}_${SHOT}_fx.hip")

    def test_the_setup_folder_is_always_locked(self):
        locks = Locks(_Documents(), SetupFolder())
        project = Path("p")
        self.assertEqual(locks.set(project, "assets\\char/", True), ["assets/char"])
        self.assertEqual(locks.set(project, "_flux_setup", True), ["assets/char"])
        self.assertTrue(locks.is_locked(project, "_flux_setup/tokens.json"))
        self.assertEqual(locks.with_setup(locks.load(project)), ["_flux_setup", "assets/char"])


class CliTest(unittest.TestCase):
    def test_config_prints_a_fresh_project_json(self):
        project = Path(tempfile.mkdtemp())
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["config", str(project)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["warnings"], [])


if __name__ == "__main__":
    unittest.main()

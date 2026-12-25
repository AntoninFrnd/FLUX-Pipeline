"""project.json rules and the ProjectSettings service on a fake file store."""

from __future__ import annotations

import unittest
from pathlib import Path

from flux_settings import ProjectSettings, SettingError
from flux_settings.core.project_settings import merge, value_errors

MODES = ("layer", "copy", "link")


class FakeFiles:
    def __init__(self, data):
        self.data = data
        self.saved = None
        self.write_ok = True

    def load(self, project):
        return dict(self.data), ["healed"]

    def schema_errors(self, data):
        return ["fps : positif attendu"] if data.get("fps", 1) <= 0 else []

    def save(self, project, data):
        self.saved = data
        return self.write_ok


class Rules(unittest.TestCase):
    def test_merge_nests_but_replaces_env_and_live_mode(self):
        base = {
            "usd": {"up_axis": "Y", "meters_per_unit": 1.0},
            "env": {"A": "1"},
            "storage": {"live_mode": {".abc": "copy"}, "live_link_threshold_gb": 2.0},
        }
        patch = {"usd": {"up_axis": "Z"}, "env": {"B": "2"}, "storage": {"live_mode": {".vdb": "link"}}}
        merged = merge(base, patch)
        self.assertEqual(merged["usd"], {"up_axis": "Z", "meters_per_unit": 1.0})
        self.assertEqual(merged["env"], {"B": "2"})
        self.assertEqual(merged["storage"], {"live_mode": {".vdb": "link"}, "live_link_threshold_gb": 2.0})

    def test_added_step_can_be_removed(self):
        base = {"usd": {"up_axis": "Y", "added_steps": {"matte": "lighting", "sfx": "layout"}}}
        merged = merge(base, {"usd": {"added_steps": {"matte": "animation"}}})
        self.assertEqual(merged["usd"], {"up_axis": "Y", "added_steps": {"matte": "animation"}})

    def test_value_errors(self):
        self.assertEqual(value_errors({}, MODES), [])
        bad = (
            {"storage": {"live_mode": {".abc": "move"}}},
            {"storage": {"live_mode": ["link"]}},
            {"storage": {"live_link_threshold_gb": 0}},
            {"storage": {"live_link_threshold_gb": True}},
            {"env": {"A": 1}},
        )
        for data in bad:
            self.assertEqual(len(value_errors(data, MODES)), 1, data)


class ProjectSettingsTests(unittest.TestCase):
    def setUp(self):
        self.files = FakeFiles({"project_id": "p1", "fps": 24, "usd": "not an object"})
        self.settings = ProjectSettings(files=self.files, live_modes=MODES, default_link_threshold_gb=2.0)

    def test_read_gives_defaults_and_warnings(self):
        view = self.settings.read(Path("P"))
        self.assertEqual(view["project_id"], "p1")
        self.assertEqual(view["values"]["usd"], {"meters_per_unit": None, "up_axis": None, "added_steps": {}})
        self.assertEqual(view["values"]["storage"], {"live_mode": {}, "live_link_threshold_gb": 2.0})
        self.assertEqual((view["live_modes"], view["warnings"]), (list(MODES), ["healed"]))

    def test_write_merges_and_saves(self):
        self.settings.write(Path("P"), {"fps": 25})
        self.assertEqual(self.files.saved["fps"], 25)
        self.assertEqual(self.files.saved["project_id"], "p1")

    def test_refusals_save_nothing(self):
        for patch in ({"project_id": "x"}, {"fps": -1}, {"env": {"A": 1}}):
            with self.assertRaises(SettingError, msg=patch):
                self.settings.write(Path("P"), patch)
        self.assertIsNone(self.files.saved)

    def test_a_failed_write_is_an_error(self):
        self.files.write_ok = False
        with self.assertRaises(SettingError):
            self.settings.write(Path("P"), {"fps": 25})


if __name__ == "__main__":
    unittest.main()

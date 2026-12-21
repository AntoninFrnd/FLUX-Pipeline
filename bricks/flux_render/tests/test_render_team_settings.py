# Per-project render team settings (render.json): defaults, validation, fallbacks.
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from flux_render.core import studio_env, team_rules
from flux_render.services import render_settings as rs

_NEUTRAL_FARM = studio_env.merge(None)["farm"]  # hermetic: no studio environment


class TeamSettingsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.file = Path(self._tmp.name) / "render.json"

    def test_defaults_on_missing_file(self):
        self.assertEqual(rs.read_settings(self.file), team_rules.DEFAULTS)
        self.assertFalse(self.file.exists())

    def test_roundtrip(self):
        out = rs.write_settings(self.file, {"priority": 50, "chunk_size": 10, "renderer": "renderman"}, {})
        self.assertEqual(out["priority"], 50)
        again = rs.read_settings(self.file)
        self.assertEqual(again, out)
        self.assertEqual(again["chunk_size"], 10)
        self.assertEqual(again["maxactive"], 0)
        self.assertEqual(json.loads(self.file.read_text("utf-8"))["schema_version"], 2)

    def test_v1_old_default_priority_migrates_to_1(self):
        # Tractor: higher goes first; school jobs are at 1. A v1 file's 100 was the old default, not a choice.
        self.file.write_text(json.dumps({"schema_version": 1, "priority": 100}), encoding="utf-8")
        self.assertEqual(rs.read_settings(self.file)["priority"], 1)
        self.file.write_text(json.dumps({"schema_version": 1, "priority": 300}), encoding="utf-8")
        self.assertEqual(rs.read_settings(self.file)["priority"], 300)
        self.file.write_text(json.dumps({"schema_version": 2, "priority": 100}), encoding="utf-8")
        self.assertEqual(rs.read_settings(self.file)["priority"], 100)

    def test_unknown_key_rejected(self):
        with self.assertRaises(ValueError) as cm:
            rs.write_settings(self.file, {"bogus": 1}, {})
        self.assertIn("bogus", str(cm.exception))

    def test_invalid_value_rejected_on_write(self):
        for bad in (
            {"priority": 0},
            {"priority": 10001},
            {"priority": True},
            {"chunk_size": 0},
            {"maxactive": -1},
            {"renderer": "arnold"},
            {"envkeys": "x"},
            {"dry_run": "no"},
        ):
            with self.assertRaises(ValueError, msg=str(bad)):
                rs.write_settings(self.file, bad, {})
        self.assertFalse(self.file.exists())

    def test_corrupted_value_falls_back_on_read(self):
        self.file.write_text(
            json.dumps(
                {
                    "priority": "high",
                    "chunk_size": 8,
                    "renderer": "x",
                    "extra": 1,
                    "schedule": {"start": "25:00", "end": "07:30"},
                }
            ),
            encoding="utf-8",
        )
        got = rs.read_settings(self.file)
        self.assertEqual(got["priority"], 1)
        self.assertEqual(got["chunk_size"], 8)
        self.assertEqual(got["renderer"], "")  # invalid value: neutral default (none)
        self.assertNotIn("extra", got)
        self.assertEqual(got["schedule"]["start"], "18:00")
        self.assertEqual(got["schedule"]["end"], "07:30")

    def test_partial_schedule_patch_keeps_stored_keys(self):
        rs.write_settings(self.file, {"schedule": {"start": "20:00", "end": "06:00"}}, {})
        out = rs.write_settings(self.file, {"schedule": {"start": "21:00"}}, {})
        self.assertEqual(out["schedule"]["end"], "06:00")

    def test_overnight_schedule_valid(self):
        out = rs.write_settings(self.file, {"schedule": {"start": "22:00", "end": "06:00"}}, {})
        self.assertEqual(out["schedule"]["start"], "22:00")
        self.assertEqual(out["schedule"]["end"], "06:00")
        self.assertFalse(out["schedule"]["kill_at_end"])  # opt-in, off by default
        self.assertFalse(team_rules.DEFAULTS["schedule"]["enabled"])

    def test_bad_hhmm_rejected(self):
        for bad in ("24:00", "9:00", "18:60", "abc", 1800):
            with self.assertRaises(ValueError, msg=str(bad)):
                rs.write_settings(self.file, {"schedule": {"start": bad}}, {})

    def test_effective_tractor_project_default(self):
        self.assertEqual(rs.effective_settings(self.file, "MyProj", _NEUTRAL_FARM)["tractor_project"], "MyProj")
        rs.write_settings(self.file, {"tractor_project": "team_a"}, {})
        self.assertEqual(rs.effective_settings(self.file, "MyProj", _NEUTRAL_FARM)["tractor_project"], "team_a")
        self.assertEqual(rs.read_settings(self.file)["tractor_project"], "team_a")

    def test_priority_warning(self):
        self.assertIsNone(team_rules.priority_warning({"priority": 1}))
        self.assertTrue(team_rules.priority_warning({"priority": 50, "maxactive": 0}))
        msg = team_rules.priority_warning({"priority": 500})
        self.assertTrue(msg)
        self.assertNotIn("—", msg)


if __name__ == "__main__":
    unittest.main()

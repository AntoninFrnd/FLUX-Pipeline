"""Settings of the dispatcher: defaults, project over pipe key by key, the program white list."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from flux_dispatcher.core.settings import DEFAULTS, SettingsError, program_executable
from flux_dispatcher.infrastructure.settings_files import SettingsFiles, load_settings


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.pipe = self.tmp / "CONFIG" / "dispatcher.json"
        write_json(
            self.pipe,
            {"backend": "local", "local": {"max_parallel": 2}, "programs": {"py": {"local": sys.executable}}},
        )

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults_without_files(self) -> None:
        settings = load_settings(SettingsFiles(pipe=self.tmp / "none.json"))
        self.assertEqual(settings["backend"], "local")
        self.assertIn("husk", settings["programs"])

    def test_project_overrides_the_pipe_key_by_key(self) -> None:
        project = self.tmp / "PROJ" / "dispatcher.json"
        write_json(project, {"backend": "tractor", "programs": {"py": {"tractor": "//srv/python.exe"}}, "priority": 50})

        settings = load_settings(SettingsFiles(pipe=self.pipe, project=project))

        self.assertEqual(
            (settings["backend"], settings["priority"], settings["local"]["max_parallel"]), ("tractor", 50, 2)
        )
        self.assertEqual(settings["programs"]["py"], {"local": sys.executable, "tractor": "//srv/python.exe"})
        self.assertIn("husk", settings["programs"])  # defaults kept

    def test_unknown_backend_and_undeclared_program(self) -> None:
        write_json(self.pipe, {"backend": "deadline"})
        with self.assertRaises(SettingsError):
            load_settings(SettingsFiles(pipe=self.pipe))
        with self.assertRaises(SettingsError):
            program_executable(DEFAULTS, "bash", "local")

    def test_numbers_are_made_valid(self) -> None:
        write_json(self.pipe, {"local": {"max_parallel": 0}, "chunk_size": "3"})
        settings = load_settings(SettingsFiles(pipe=self.pipe))
        self.assertEqual((settings["local"]["max_parallel"], settings["chunk_size"]), (1, 3))

    def test_merge_never_changes_the_defaults(self) -> None:
        write_json(self.pipe, {"programs": {"husk": {"local": "C:/husk.exe"}}})
        load_settings(SettingsFiles(pipe=self.pipe))
        self.assertEqual(DEFAULTS["programs"]["husk"]["local"], "husk")


if __name__ == "__main__":
    unittest.main()

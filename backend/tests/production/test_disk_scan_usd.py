# The disk scan reads the ADR 0097 trees. Reserved folders are never a step or a task
# (2026-09-19: a "USD" task with version folders as subtasks was copied into other shots).

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_naming.tokens import build_default_tokens
from features.production.api import scan_project_assets, scan_project_shots


class ShotScan(unittest.TestCase):
    def test_reserved_folders_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            shot = project / "shots" / "001" / "0010"
            (shot / "anim" / "blocking").mkdir(parents=True)
            (shot / "anim" / "ref").mkdir(parents=True)
            (shot / "usd" / "v001").mkdir(parents=True)
            (shot / "layout").mkdir()                       # empty step: not listed
            (project / "shots" / "001" / "work" / "houdini").mkdir(parents=True)
            found = scan_project_shots(project, build_default_tokens())
            self.assertEqual(found, [
                {"seq": "001", "shot": None, "steps": []},
                {"seq": "001", "shot": "0010", "steps": [{"step": "anim", "tasks": ["blocking"]}]},
            ])

    def test_folders_with_an_invalid_name_are_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            shot = project / "shots" / "001" / "0010"
            for folder in ("My step/blocking", "v001/blocking", "anim/My task", "anim/w001", "anim/blocking"):
                (shot / folder).mkdir(parents=True)
            found = scan_project_shots(project, build_default_tokens())
            self.assertEqual(found[1]["steps"], [{"step": "anim", "tasks": ["blocking"]}])

    def test_episode_folders_hold_sequences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "shots" / "002" / "010" / "0020").mkdir(parents=True)
            tokens = build_default_tokens()
            tokens["ep"] = ["002"]
            found = scan_project_shots(project, tokens)
            self.assertEqual([(e["seq"], e["shot"]) for e in found], [("010", None), ("010", "0020")])


class AssetScan(unittest.TestCase):
    def test_assets_of_every_type_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            hero = project / "assets" / "char" / "hero"
            (hero / "rig" / "rigging").mkdir(parents=True)
            (hero / "usd").mkdir()
            (project / "assets" / "set" / "city").mkdir(parents=True)
            (project / "assets" / "other" / "x").mkdir(parents=True)   # not a type token
            found = scan_project_assets(project, build_default_tokens())
            self.assertEqual(found, [
                {"type": "char", "name": "hero", "steps": [{"step": "rig", "tasks": ["rigging"]}]},
                {"type": "set", "name": "city", "steps": []},
            ])


if __name__ == "__main__":
    unittest.main()

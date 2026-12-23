# test_token_heal.py — heal_tokens_from_disk adopts on-disk assets / shots (ADR 0097 folders).

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from core.tokens_store import load_tokens, save_tokens
from features.folder_manager.api import create_asset, heal_tokens_from_disk, list_assets
from flux_naming.tokens import build_default_tokens


class TokenHealFromDisk(unittest.TestCase):
    def setUp(self) -> None:
        self.proj = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.proj, True)
        save_tokens(self.proj, build_default_tokens())

    def test_adds_missing_name_token_for_ondisk_asset(self):
        (self.proj / "assets" / "char" / "utah").mkdir(parents=True)
        (self.proj / "assets" / "unknowntype" / "x").mkdir(parents=True)   # not a type token
        self.assertEqual(heal_tokens_from_disk(self.proj), 1)
        self.assertEqual(load_tokens(self.proj)["name"], {"utah": "char"})

    def test_does_not_overwrite_existing_name_token(self):
        (self.proj / "assets" / "char" / "utah").mkdir(parents=True)
        tokens = load_tokens(self.proj)
        tokens["name"]["utah"] = "props"
        save_tokens(self.proj, tokens)
        heal_tokens_from_disk(self.proj)
        self.assertEqual(load_tokens(self.proj)["name"]["utah"], "props")

    def test_adds_seq_and_shot_tokens(self):
        (self.proj / "shots" / "010" / "0020").mkdir(parents=True)
        heal_tokens_from_disk(self.proj)
        tokens = load_tokens(self.proj)
        self.assertIn("010", tokens["seq"])
        self.assertIsNone(tokens["seq"]["010"])
        self.assertIn("010/0020", tokens["shot"])

    def test_episode_level_when_the_project_has_episodes(self):
        tokens = load_tokens(self.proj)
        tokens["ep"] = ["001"]
        save_tokens(self.proj, tokens)
        (self.proj / "shots" / "001" / "010" / "0020").mkdir(parents=True)
        heal_tokens_from_disk(self.proj)
        tokens = load_tokens(self.proj)
        self.assertEqual(tokens["seq"]["010"], "001")
        self.assertIn("010/0020", tokens["shot"])

    def test_adds_the_steps_with_a_valid_free_name(self):
        for name in ("sculpt", "geo", "usd", "work", "v001", "w001", "My step"):
            (self.proj / "assets" / "char" / "utah" / name).mkdir(parents=True)
        (self.proj / "shots" / "010" / "0020" / "fxFire").mkdir(parents=True)
        before = load_tokens(self.proj)
        heal_tokens_from_disk(self.proj)
        tokens = load_tokens(self.proj)
        self.assertEqual(tokens["step"], [*before["step"], "sculpt"])
        self.assertEqual(tokens["step_shot"], [*before["step_shot"], "fxFire"])

    def test_idempotent_second_run_adds_nothing(self):
        (self.proj / "assets" / "char" / "utah").mkdir(parents=True)
        (self.proj / "shots" / "010" / "0020").mkdir(parents=True)
        self.assertEqual(heal_tokens_from_disk(self.proj), 3)
        self.assertEqual(heal_tokens_from_disk(self.proj), 0)


class CreateAsset(unittest.TestCase):
    def setUp(self) -> None:
        self.proj = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.proj, True)
        save_tokens(self.proj, build_default_tokens())

    def test_root_and_token(self):
        path = create_asset(self.proj, "char", "Big Rock")
        self.assertEqual(path, self.proj / "assets" / "char" / "bigRock")
        self.assertTrue(path.is_dir())
        self.assertEqual(list_assets(self.proj, "char"), ["bigRock"])
        with self.assertRaises(FileExistsError):
            create_asset(self.proj, "char", "bigRock")
        with self.assertRaises(ValueError):
            create_asset(self.proj, "char", "bigrock")

    def test_unknown_type_and_name_of_another_type_are_refused(self):
        with self.assertRaises(ValueError):
            create_asset(self.proj, "vehicle", "car")
        create_asset(self.proj, "char", "hero")
        with self.assertRaises(ValueError):
            create_asset(self.proj, "props", "hero")


if __name__ == "__main__":
    unittest.main()

# Live 2026-09-19: a shot archived from Production kept its shot token and came back.
# ADR 0097: tokens.json holds no path, the folder of each token comes from flux_naming.layout.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from core.tokens_store import load_tokens, save_tokens
from flux_naming.tokens import build_default_tokens
from features.production import api as archive


class ArchiveDropsTokens(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_archtok_"))
        tokens = build_default_tokens()
        tokens["seq"] = {"001": None, "002": None}
        tokens["shot"] = {"001/0010": {}, "001/0100": {}, "002/0010": {}}
        tokens["name"] = {"dingo": "char"}
        save_tokens(self.project, tokens)
        for rel in ("shots/001/0010", "shots/002/0010", "assets/char/dingo"):
            (self.project / rel).mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.project, ignore_errors=True)

    def test_a_shot_archive_drops_only_its_token(self) -> None:
        archive.archive_folder(self.project, "shots/001/0010")
        self.assertEqual(archive.drop_tokens_under(self.project, "shots/001/0010"), ["shot/001/0010"])
        self.assertEqual(sorted(load_tokens(self.project)["shot"]), ["001/0100", "002/0010"])

    def test_a_sequence_archive_drops_its_shots(self) -> None:
        removed = archive.drop_tokens_under(self.project, "shots\\002")
        self.assertEqual(removed, ["seq/002", "shot/002/0010"])
        self.assertIn("001", load_tokens(self.project)["seq"])

    def test_an_asset_archive_drops_its_name(self) -> None:
        self.assertEqual(archive.drop_tokens_under(self.project, "assets/char/dingo"), ["name/dingo"])
        self.assertEqual(archive.drop_tokens_under(self.project, ""), [])


if __name__ == "__main__":
    unittest.main()

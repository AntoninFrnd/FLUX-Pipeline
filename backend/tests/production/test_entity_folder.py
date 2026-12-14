# B1 (2026-09-28): Production opens a sequence / shot in the Folder Manager.
# The folder comes from the layout (ADR 0097); count=False skips the file walk.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from core.tokens_store import save_tokens
from flux_naming.tokens import build_default_tokens
from features.production import api as archive


class EntityFolder(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_entfold_"))
        self.tokens = build_default_tokens()
        self.tokens["seq"] = {"001": None}
        self.tokens["shot"] = {"001/0010": {}}
        self.tokens["name"] = {"dingo": "char"}
        save_tokens(self.project, self.tokens)
        shot = self.project / "shots/001/0010/anim"
        shot.mkdir(parents=True)
        (shot / "a.ma").write_text("x")

    def tearDown(self) -> None:
        shutil.rmtree(self.project, ignore_errors=True)

    def test_shot_folder_is_resolved_from_the_layout(self) -> None:
        rel = archive.resolve_entity_rel(self.project, "shot", seq="001", shot="0010")
        self.assertEqual(rel, "shots/001/0010")
        self.assertEqual(archive.inspect_folder(self.project, rel)["file_count"], 1)

    def test_episode_of_the_sequence_is_in_the_path(self) -> None:
        self.tokens["ep"] = ["002"]
        self.tokens["seq"]["001"] = "002"
        save_tokens(self.project, self.tokens)
        self.assertEqual(archive.resolve_entity_rel(self.project, "seq", seq="001"), "shots/002/001")

    def test_asset_type_comes_from_the_name_token(self) -> None:
        self.assertEqual(archive.resolve_entity_rel(self.project, "asset", name="dingo"), "assets/char/dingo")
        self.assertIsNone(archive.resolve_entity_rel(self.project, "asset", name="nobody"))

    def test_count_false_skips_the_walk(self) -> None:
        info = archive.inspect_folder(self.project, "shots/001", count=False)
        self.assertEqual(info, {"rel_path": "shots/001", "exists": True, "file_count": 0})

    def test_missing_folder_is_reported(self) -> None:
        rel = archive.resolve_entity_rel(self.project, "shot", seq="001", shot="0020")
        self.assertFalse(archive.inspect_folder(self.project, rel, count=False)["exists"])


if __name__ == "__main__":
    unittest.main()

"""Renaming an asset: refused while its folder holds files, else the folder on disk follows the new name."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.tokens_store import load_tokens, save_tokens
from features.folder_manager import api as folders
from features.production import api as prod
from flux_naming.tokens import build_default_tokens


def _planning() -> dict:
    return {
        "sequences": [],
        "shots": [],
        "assets": [
            {"id": "a_1", "type": "char", "name": "raptor", "origin": "auto", "steps": []},
            {"id": "a_2", "type": "props", "name": "nest", "steps": []},
        ],
    }


class RenameAsset(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / "proj"
        self.project.mkdir()
        save_tokens(self.project, build_default_tokens())
        folders.create_asset(self.project, "char", "raptor")

    def test_an_asset_with_files_is_refused(self) -> None:
        published = self.project / "assets/char/raptor/model/render/main/v001/raptor_v001.abc"
        published.parent.mkdir(parents=True)
        published.write_text("x", encoding="utf-8")

        found = prod.asset_rename_blockers(self.project, "char", "raptor")

        self.assertEqual(found, ["assets/char/raptor/model/render/main/v001/raptor_v001.abc"])

    def test_an_empty_asset_leaves_nothing_behind_its_old_name(self) -> None:
        self.assertEqual(prod.asset_rename_blockers(self.project, "char", "raptor"), [])
        planning = _planning()

        prod.rename_asset_in_production(planning, "char", "raptor", "dino")
        archived = prod.archive_renamed_asset(self.project, "char", "raptor")
        prod.sync_production_to_disk(self.project, planning)

        self.assertEqual(planning["assets"][0]["name"], "dino")
        self.assertTrue(archived.startswith("ARCHIVE/"))
        self.assertFalse((self.project / "assets/char/raptor").exists())
        self.assertTrue((self.project / "assets/char/dino").is_dir())
        names = load_tokens(self.project)["name"]
        self.assertIn("dino", names)
        self.assertNotIn("raptor", names)

    def test_a_folder_that_flux_did_not_make_is_left_as_it_is(self) -> None:
        note = self.project / "mes_refs/raptor/note.txt"
        note.parent.mkdir(parents=True)
        note.write_text("mine", encoding="utf-8")
        planning = _planning()

        prod.rename_asset_in_production(planning, "char", "raptor", "dino")
        prod.archive_renamed_asset(self.project, "char", "raptor")
        prod.sync_production_to_disk(self.project, planning)
        prod.archive_folder(self.project, "assets/char/dino")

        kept = list((self.project / "mes_refs").rglob("*"))
        self.assertEqual(sorted(path.name for path in kept), ["note.txt", "raptor"])
        self.assertEqual(note.read_text(encoding="utf-8"), "mine")

    def test_a_taken_or_invalid_name_is_refused(self) -> None:
        for name in ("nest", "", "../"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                prod.rename_asset_in_production(_planning(), "char", "raptor", name)


if __name__ == "__main__":
    unittest.main()

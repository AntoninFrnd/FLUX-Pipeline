"""Add a scene file to a work: the next version, the file kept, nothing left behind by a failed copy."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_work import WorkError, WorkRef, software_of
from flux_work.infrastructure import work_store
from flux_work.services import add_scene as adding

REF = WorkRef(project="PROJ", task="texture", software="substance_painter", type="char", name="utah")


class AddScene(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "work"
        self.source = self.root / "mine.spp"
        self.source.write_text("scene", encoding="utf-8")

    def add(self, source: Path) -> dict:
        return adding.add_scene(self.folder, REF, source, author="a", host="h", comment="first")

    def test_each_file_added_is_the_next_version_and_the_file_stays(self) -> None:
        first, second = self.add(self.source), self.add(self.source)

        self.assertEqual((first["version"], second["version"]), ("w001", "w002"))
        self.assertEqual(Path(second["scene"]).read_text(encoding="utf-8"), "scene")
        self.assertTrue(self.source.is_file())
        listed = work_store.list_versions(self.folder)
        self.assertEqual([version["comment"] for version in listed], ["first", "first"])

    def test_a_missing_file_or_a_failed_copy_leaves_no_version(self) -> None:
        with self.assertRaises(WorkError):
            self.add(self.root / "gone.spp")
        full_disk = mock.patch.object(adding.shutil, "copyfile", side_effect=OSError("disk full"))
        with full_disk, self.assertRaisesRegex(WorkError, "disk full"):
            self.add(self.source)

        self.assertEqual(work_store.list_versions(self.folder), [])

    def test_the_copy_of_a_frozen_scene_keeps_its_usd_versions(self) -> None:
        frozen = Path(f"{self.source}.usd_versions.json")
        frozen.write_text('{"pins": {"usd/live/a.usd": "usd/v001/a.usd"}}', encoding="utf-8")

        scene = Path(self.add(self.source)["scene"])

        copied = json.loads(Path(f"{scene}.usd_versions.json").read_text(encoding="utf-8"))["pins"]
        found = {
            (scene.parent / live).resolve(): (scene.parent / version).resolve() for live, version in copied.items()
        }
        usd = self.root.resolve() / "usd"
        self.assertEqual(found, {usd / "live/a.usd": usd / "v001/a.usd"})

    def test_the_extension_tells_the_software(self) -> None:
        softwares = [software_of(name) for name in ("a.SPP", "b.ma", "c.hiplc", "d.zpr", "e.blend", "f.umap")]
        self.assertEqual(softwares, ["substance_painter", "maya", "houdini", "zbrush", "blender", ""])


if __name__ == "__main__":
    unittest.main()

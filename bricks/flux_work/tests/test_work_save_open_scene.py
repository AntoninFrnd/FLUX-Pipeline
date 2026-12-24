"""Saving the open scene from FLUX: a new version each time, a question before any surprise, no trace of a failure."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_work import SceneState, SessionError, WorkError, WorkRef
from flux_work.infrastructure import work_store
from flux_work.services.save_open_scene import save_open_scene

RIG = WorkRef(project="PROJ", task="rig", software="maya", type="char", name="utah")


class FakeMaya:
    """A Maya whose open scene takes the name it is saved under."""

    def __init__(self, path: str = "") -> None:
        self.path = path
        self.broken = False

    def state(self):
        return SceneState(path=self.path, ext=".ma", software_version="2025")

    def save_as(self, path, ref, version):
        if self.broken:
            raise SessionError("disque plein")
        Path(path).write_text("scene", encoding="utf-8")
        self.path = path


class SaveOpenScene(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.folder = self.root / "rig"
        self.maya = FakeMaya()

    def save(self, author="LEA", maya=None, folder=None, **options):
        return save_open_scene(folder or self.folder, RIG, maya or self.maya, author=author, host="PC1", **options)

    def kinds(self, answer):
        self.assertFalse(answer["saved"])
        return [question["kind"] for question in answer["questions"]]

    def test_the_first_version_then_the_next_ones_need_no_question(self):
        first = self.save(comment="blocking")
        second = self.save()

        self.assertEqual((first["version"], second["version"]), ("w001", "w002"))
        self.assertEqual((first["comment"], second["based_on"]), ("blocking", "w001"))
        self.assertTrue((self.folder / "w001.ma").is_file())
        self.assertEqual(work_store.read_lock(self.folder)["author"], "LEA")

    def test_a_scene_from_somewhere_else_is_asked_about(self):
        self.save()
        stranger = FakeMaya(str(self.root / "essai.ma"))

        self.assertEqual(self.kinds(self.save(maya=stranger)), ["other_scene"])
        self.assertEqual(len(work_store.list_versions(self.folder)), 1)
        self.assertEqual(self.save(maya=stranger, confirmed=True)["version"], "w002")

    def test_a_scene_without_a_name_is_saved_as_the_next_version(self):
        self.save()

        self.assertEqual(self.save(maya=FakeMaya())["version"], "w002")

    def test_the_scene_of_another_work_is_asked_about_even_for_a_first_version(self):
        self.save()

        self.assertEqual(self.kinds(self.save(folder=self.root / "geo")), ["other_scene"])

    def test_a_newer_version_is_asked_about(self):
        self.save()
        late = FakeMaya(self.maya.path)
        self.save()

        self.assertEqual(self.kinds(self.save(maya=late)), ["newer_version"])

    def test_the_lock_of_someone_else_is_asked_about_then_taken_over(self):
        self.save()

        self.assertEqual(self.kinds(self.save(author="TOM")), ["locked"])
        self.save(author="TOM", confirmed=True)
        lock = work_store.read_lock(self.folder)
        self.assertEqual((lock["author"], lock["taken_from"]["author"]), ("TOM", "LEA"))

    def test_a_failed_save_leaves_no_version_and_no_lock(self):
        self.maya.broken = True

        with self.assertRaisesRegex(WorkError, "disque plein"):
            self.save()
        self.assertEqual(work_store.list_versions(self.folder), [])
        self.assertIsNone(work_store.read_lock(self.folder))


if __name__ == "__main__":
    unittest.main()

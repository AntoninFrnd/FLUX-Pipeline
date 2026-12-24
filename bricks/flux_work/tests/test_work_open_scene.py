"""Going on from a saved scene and starting a task from FLUX: a copy each time, a question before anything is lost."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_work import SceneSetup, SceneState, SessionError, WorkError, WorkRef
from flux_work.infrastructure import work_store
from flux_work.services.open_scene import resume_scene, start_scene

ANIM = WorkRef(project="PROJ", task="anim", software="maya", seq="010", shot="0020")
SETUP = SceneSetup(fps=25.0, frames=(1001, 1050))


class FakeMaya:
    """A Maya that opens and saves files, or refuses to."""

    def __init__(self, path: str = "", modified: bool = False, version: str = "2025") -> None:
        self.open_scene = SceneState(path=path, ext=".ma", software_version=version, modified=modified)
        self.setup: SceneSetup | None = None
        self.broken = False

    def state(self):
        return self.open_scene

    def save_as(self, path, ref, version):
        self._refuse()
        Path(path).write_text("scene", encoding="utf-8")
        self.open(path)

    def open(self, path):
        self._refuse()
        self.open_scene = SceneState(path=path, ext=".ma", software_version="2025")

    def new(self, setup):
        self.setup = setup
        self.open_scene = SceneState(path="", ext=".ma", software_version="2025", modified=True)

    def _refuse(self):
        if self.broken:
            raise SessionError("disque plein")


class OpenScene(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name) / "anim"

    def start(self, maya, author="LEA", **options):
        return start_scene(self.folder, ANIM, maya, SETUP, author=author, host="PC1", **options)

    def resume(self, maya, version="w001", author="LEA", **options):
        return resume_scene(self.folder, ANIM, maya, version=version, author=author, host="PC1", **options)

    def kinds(self, answer):
        self.assertFalse(answer["opened"])
        return [question["kind"] for question in answer["questions"]]

    def test_starting_saves_the_first_version_on_the_frames_of_the_shot(self):
        maya = FakeMaya()

        started = self.start(maya)

        self.assertEqual((started["opened"], started["version"]), (True, "w001"))
        self.assertEqual(maya.setup, SETUP)
        self.assertTrue((self.folder / "w001.ma").is_file())
        self.assertEqual(work_store.read_lock(self.folder)["author"], "LEA")

    def test_a_started_task_is_not_started_again(self):
        self.start(FakeMaya())

        with self.assertRaisesRegex(WorkError, "reprends-la"):
            self.start(FakeMaya())

    def test_resuming_opens_a_copy_and_leaves_the_saved_scene_alone(self):
        self.start(FakeMaya())
        maya = FakeMaya()

        resumed = self.resume(maya)

        self.assertEqual((resumed["version"], resumed["based_on"]), ("w002", "w001"))
        self.assertEqual(Path(maya.open_scene.path), self.folder / "w002.ma")
        self.assertEqual((self.folder / "w001.ma").read_text(encoding="utf-8"), "scene")

    def test_unsaved_changes_of_the_open_scene_are_asked_about(self):
        self.start(FakeMaya())
        busy = FakeMaya(path="D:/essai.ma", modified=True)

        self.assertEqual(self.kinds(self.resume(busy)), ["unsaved"])
        self.assertEqual(len(work_store.list_versions(self.folder)), 1)
        self.assertTrue(self.resume(busy, confirmed=True)["opened"])

    def test_a_task_held_by_someone_else_is_asked_about(self):
        self.start(FakeMaya())

        self.assertEqual(self.kinds(self.resume(FakeMaya(), author="TOM")), ["locked"])

    def test_the_open_version_and_a_newer_software_are_refused(self):
        maya = FakeMaya()
        self.start(maya)

        with self.assertRaisesRegex(WorkError, "deja ouverte"):
            self.resume(maya)
        with self.assertRaisesRegex(WorkError, "plus recente"):
            self.resume(FakeMaya(version="2024"))

    def test_a_first_save_that_fails_leaves_nothing(self):
        maya = FakeMaya()
        maya.broken = True

        with self.assertRaisesRegex(WorkError, "disque plein"):
            self.start(maya)

        self.assertEqual(work_store.list_versions(self.folder), [])


if __name__ == "__main__":
    unittest.main()

"""What the Production page reads and writes on disk: the real file of a publish, and only the shots that changed."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_usd import BuildReport, Finding, Level
from routers import production as router


class ChangedShots(unittest.TestCase):
    def _assembled(self, changed_shots: list[tuple[str, str]], report: object) -> tuple[list[dict], list]:
        """What the answer of the save says, and the shots that an open Houdini has to read again."""
        written: list[tuple[str, str]] = []
        with (
            mock.patch("features.usd.api.find_changed_shots", create=True, return_value=changed_shots),
            mock.patch("features.usd.api.refresh_shot", create=True, return_value=(report, "")),
            mock.patch.object(router, "get_project_path", return_value=Path("proj")),
        ):
            answer = router._assemble_changed_shots("proj", {}, {}, written)
        return answer, written

    def test_a_save_without_change_writes_no_shot(self) -> None:
        self.assertEqual(self._assembled([], None), ([], []))

    def test_the_changed_shot_is_written(self) -> None:
        answer, written = self._assembled([("010", "0020")], BuildReport(["shot.usda"], []))
        self.assertEqual(answer, [{"seq": "010", "shot": "0020", "warnings": []}])
        self.assertEqual(written, [("010", "0020")])

    def test_a_shot_that_cannot_be_written_says_why(self) -> None:
        broken = Finding(Level.BLOCKING, "unreadable", "hero", "not a USD file")
        answer, written = self._assembled([("010", "0020")], BuildReport([], [broken]))
        self.assertEqual((answer[0]["warnings"], written), (["unreadable: not a USD file"], []))


class PublishPaths(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)

    def _path(self, on_disk: str, folder: str, file: str) -> str | None:
        if on_disk:
            path = self.project / on_disk
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        event = {"dest_folder": f"$FLUX/DOSSIER_PROJETS/proj/{folder}", "file": file}
        router._attach_publish_paths(self.project, {"a|b": [event]})
        return event.get("path")

    def test_the_journal_of_a_file_publish_points_at_live(self) -> None:
        self.assertEqual(self._path("a/main/v002/x_v002.abc", "a/main/live", "x_v002.abc"), "a/main/v002/x_v002.abc")

    def test_a_layered_usd_has_no_number_in_its_name(self) -> None:
        self.assertEqual(self._path("a/main/v002/x.usd", "a/main", "x_v002.usd"), "a/main/v002/x.usd")

    def test_a_houdini_publish_points_at_its_version(self) -> None:
        self.assertEqual(self._path("a/main/v001/x_v001.abc", "a/main/v001", "x_v001.abc"), "a/main/v001/x_v001.abc")

    def test_a_deleted_version_has_no_path(self) -> None:
        self.assertIsNone(self._path("", "a/main/live", "x_v009.abc"))


if __name__ == "__main__":
    unittest.main()

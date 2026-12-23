"""What the Production page reads and writes on disk: the real file of a publish, and only the shots that changed."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from routers import production as router

SHOT_PLANNING = {
    "sequences": [{"id": "q_1", "name": "010"}],
    "shots": [
        {"id": "s_1", "seq_id": "q_1", "name": "0010", "frame_start": 1001, "frame_end": 1010},
        {"id": "s_2", "seq_id": "q_1", "name": "0020", "frame_start": 1001, "frame_end": 1010},
    ],
    "assets": [],
}


class ShotStages(unittest.TestCase):
    def _written(self, after: dict) -> list[str]:
        with (
            mock.patch("features.usd.api.write_stage", return_value={"version": "v001"}),
            mock.patch.object(router, "get_project_path", return_value=Path("proj")),
        ):
            return router._refresh_changed_shot_stages("proj", SHOT_PLANNING, after)

    def test_a_save_without_change_writes_no_stage(self) -> None:
        self.assertEqual(self._written(copy.deepcopy(SHOT_PLANNING)), [])

    def test_only_the_changed_shot_is_written(self) -> None:
        after = copy.deepcopy(SHOT_PLANNING)
        after["shots"][1]["frame_end"] = 1050
        self.assertEqual(self._written(after), ["010_0020 v001"])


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

    def test_the_journal_of_a_file_publish_points_at_last(self) -> None:
        self.assertEqual(self._path("a/main/v002/x_v002.abc", "a/main/last", "x_v002.abc"), "a/main/v002/x_v002.abc")

    def test_a_layered_usd_has_no_number_in_its_name(self) -> None:
        self.assertEqual(self._path("a/main/v002/x.usd", "a/main", "x_v002.usd"), "a/main/v002/x.usd")

    def test_a_houdini_publish_points_at_its_version(self) -> None:
        self.assertEqual(self._path("a/main/v001/x_v001.abc", "a/main/v001", "x_v001.abc"), "a/main/v001/x_v001.abc")

    def test_a_deleted_version_has_no_path(self) -> None:
        self.assertIsNone(self._path("", "a/main/last", "x_v009.abc"))


if __name__ == "__main__":
    unittest.main()

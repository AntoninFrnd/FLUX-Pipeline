"""A free folder publishes like any other, and nothing FLUX does by itself enters the artists' own folders.

The free step and task come from POST /folder/task-folder or straight from Windows Explorer. The routes are the real
ones, on a temporary FLUX root.
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient
from tests.bricks_baseline._fixture import PROJECT, BaselineProject

import main

UTAH = {"type": "char", "name": "utah"}
SHOT = {"seq": "010", "shot": "0010"}
# No Flows hook and no Discord message leaves a test.
QUIET = {"FLUX_FLOWS_HOOKS": "0", "FLUX_NOTIFY": "0"}


class _TempProject(unittest.TestCase):
    def setUp(self) -> None:
        self.flux = BaselineProject(usd=False)
        self.flux.start()
        self.addCleanup(self.flux.stop)
        for patch in (
            mock.patch.dict(os.environ, QUIET),
            mock.patch("features.folder_manager.api.create_sequence_render_scene_async"),
            mock.patch("routers.production._require_role"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

        self.project = self.flux.project
        (self.project / "shots/010/0010").mkdir(parents=True)
        self.client = TestClient(main.app)

    def get(self, route: str, **params: str) -> Any:
        answer = self.client.get(route, params=params)
        self.assertEqual(answer.status_code, 200, answer.text)
        return answer.json()

    def post(self, route: str, body: dict[str, Any]) -> Any:
        answer = self.client.post(route, json=body)
        self.assertEqual(answer.status_code, 200, answer.text)
        return answer.json()

    def publish(self, base: str) -> Path:
        source = self.flux.root / "export.abc"
        source.write_text("cache", encoding="utf-8")
        body = {
            "source_path": str(source),
            "project_name": PROJECT,
            "description": "first try",
            "user": "LEA",
            "target_name": f"{base}.abc",
        }
        answer = self.post("/publish", body)
        self.assertTrue(answer["success"], answer["message"])
        return Path(answer["dest_path"])


class FreeFolderPublish(_TempProject):
    def test_an_asset_folder_made_in_flux(self) -> None:
        self.post("/folder/task-folder", {"project": PROJECT, **UTAH, "step": "sculpt", "task": "zbrush"})
        self._check_publish("asset", UTAH, "assets/char/utah", "char_utah", "sculpt", "zbrush")

    def test_a_shot_folder_made_in_flux(self) -> None:
        self.post("/folder/task-folder", {"project": PROJECT, **SHOT, "step": "FX fire", "task": "Big Flames"})
        self._check_publish("shot", SHOT, "shots/010/0010", "sq010_sh0010", "fxFire", "bigFlames")

    def test_an_asset_folder_made_in_the_explorer(self) -> None:
        (self.project / "assets/char/utah/sculpt/zbrush").mkdir(parents=True)
        self._check_publish("asset", UTAH, "assets/char/utah", "char_utah", "sculpt", "zbrush")

    def test_a_shot_folder_made_in_the_explorer(self) -> None:
        (self.project / "shots/010/0010/fxFire/bigFlames").mkdir(parents=True)
        self._check_publish("shot", SHOT, "shots/010/0010", "sq010_sh0010", "fxFire", "bigFlames")

    def _check_publish(self, mode: str, entity: dict[str, str], root: str, slots: str, step: str, task: str) -> None:
        # The Publisher offers the step and the task before anything is published.
        section = "step_shot" if mode == "shot" else "step"
        self.assertIn(step, self.get(f"/folder/projects/{PROJECT}/tokens")["tokens"][section])
        asked = {"project": PROJECT, "mode": mode, **entity}
        self.assertIn(step, self.get("/folder/suggest", field="step", **asked)["suggestions"])
        self.assertEqual(self.get("/folder/suggest", field="task", step=step, **asked)["suggestions"], [task])
        self.assertEqual(self._production_row(mode, step)["known_tasks"], [task])

        base = f"{PROJECT}_{slots}_{step}_{task}_main"
        last = self.publish(base)

        folder = self.project / root / step / task / "main"
        self.assertEqual(last, folder / "last" / f"{base}_last.abc")
        self.assertEqual(last.read_text(encoding="utf-8"), "cache")
        self.assertTrue((folder / "v001" / f"{base}_v001.abc").is_file())
        self.assertIn("first try", (folder / "modif_logs.json").read_text(encoding="utf-8"))
        variants = self.get("/folder/suggest", field="variant", step=step, task=task, **asked)["suggestions"]
        self.assertEqual(variants, ["main"])

        row = self._production_row(mode, step)
        published = self._production()["publishes_by_step"][f"{row['entity']}|{row['id']}"]
        self.assertEqual([(event["step"], event["task"]) for event in published], [(step, task)])

    def _production(self) -> Any:
        from features.production.api import invalidate_scan_cache

        invalidate_scan_cache()  # folders made in the explorer are read after the one second cache
        return self.get(f"/production/{PROJECT}")

    def _production_row(self, mode: str, step: str) -> dict[str, Any]:
        entity_id = "s_1" if mode == "shot" else "a_1"
        for entity in self._production()["production"]["shots" if mode == "shot" else "assets"]:
            for row in entity.get("steps", []):
                if entity["id"] == entity_id and step in row["step_tokens"]:
                    return {**row, "entity": entity_id}
        self.fail(f"{step} is not a step of {entity_id} in Production")


_watched: list[str] = []
_touched: list[str] = []


def _note_access(event: str, args: tuple[Any, ...]) -> None:
    """Audit hook: note every listing, opening, move or removal below a watched folder."""
    if not _watched or not event.startswith(("open", "os.", "shutil.")):
        return
    for value in args:
        if isinstance(value, (str, os.PathLike)) and os.fspath(value).lower().startswith(_watched[0]):
            _touched.append(f"{event} {os.fspath(value)}")


class ArtistFoldersStayUntouched(_TempProject):
    def setUp(self) -> None:
        super().setUp()
        self.artist = self.project / "user" / "LEA"
        # Named like what FLUX looks for elsewhere: a scan entering the folder would take them.
        for rel in (
            "note.txt",
            f"{PROJECT}_char_utah_geo_modeling_main_v001.abc",
            "assets/char/utah/geo/modeling/main/v001/old.abc",
            "shots/010/0010/work/houdini/fx/backup/w001_bak1.hip",
        ):
            path = self.artist / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rel, encoding="utf-8")
        self.before = self._content()

        sys.addaudithook(_note_access)
        _touched.clear()
        _watched.append(str(self.artist).lower())
        self.addCleanup(_watched.clear)

    def _content(self) -> dict[str, tuple[str, int]]:
        files = [path for path in self.artist.rglob("*") if path.is_file()]
        return {str(path): (path.read_text(encoding="utf-8"), path.stat().st_mtime_ns) for path in files}

    def _check_untouched(self) -> None:
        _watched.clear()
        self.assertEqual(_touched, [])
        self.assertEqual(self._content(), self.before)

    def test_the_watch_sees_a_read(self) -> None:
        (self.artist / "note.txt").read_text(encoding="utf-8")
        self.assertTrue(_touched)

    def test_publish(self) -> None:
        self.publish(f"{PROJECT}_char_utah_geo_modeling_main")
        self._check_untouched()

    def test_sync_both_ways(self) -> None:
        shown = self.get(f"/production/{PROJECT}")
        self.get(f"/folder/projects/{PROJECT}/tokens")
        production = shown["production"]
        production["assets"].append({"id": "a_9", "type": "props", "name": "crate", "steps": []})
        body = {"production": production, "base_version": shown.get("production_version")}
        answer = self.client.put(f"/production/{PROJECT}", json=body)
        self.assertEqual(answer.status_code, 200, answer.text)
        self.assertTrue((self.project / "assets/props/crate").is_dir())
        self._check_untouched()

    def test_rename(self) -> None:
        self.post(f"/production/{PROJECT}/rename-seq-shot", {"kind": "shot", **SHOT, "new": "0015"})
        self.post(f"/production/{PROJECT}/rename-seq-shot", {"kind": "seq", "seq": "010", "new": "020"})
        self.assertTrue((self.project / "shots/020/0015").is_dir())
        self._check_untouched()

    def test_archive(self) -> None:
        self.post(f"/production/{PROJECT}/archive", {"rel_path": "assets/char/utah"})
        self.post(f"/production/{PROJECT}/delete-seq-shot", {"kind": "seq", "seq": "010"})
        self.assertFalse((self.project / "assets/char/utah").exists())
        self.assertFalse((self.project / "shots/010").exists())
        self._check_untouched()


if __name__ == "__main__":
    unittest.main()

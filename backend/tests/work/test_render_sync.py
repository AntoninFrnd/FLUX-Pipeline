# Render Work <-> Production Timeline (2026-10-10): three-way compare scene / base
# version / Production. Houdini edits are pushed at Save, Timeline edits pulled at opening,
# both sides changed = conflict, unknown shot = create, new Timeline shot = missing block.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from features.work import api as ws
from features.production import api as store
from routers import work as work_router


def _production(**ranges) -> dict:
    data = {"sequences": [], "shots": [], "assets": []}
    seq = store.add_sequence(data, "seq010")
    for name, rng in ranges.items():
        shot = store.add_shot(data, seq["id"], name)
        if rng:
            shot["frame_start"], shot["frame_end"] = rng
    return data


def _blocks(**ranges) -> list[dict]:
    return [{"block": "shot%03d" % (i + 1), "shot": name, "range": list(rng) if rng else None}
            for i, (name, rng) in enumerate(ranges.items())]


class Plan(unittest.TestCase):
    def test_houdini_edit_is_pushed_timeline_edit_is_pulled(self) -> None:
        base = _blocks(sh010=(1001, 1040), sh020=(1001, 1050))
        scene = _blocks(sh010=(1001, 1099), sh020=(1001, 1050))
        prod = _production(sh010=(1001, 1040), sh020=(1001, 1077))
        got = ws.render_plan(scene, base, prod, "seq010")
        self.assertEqual(got["push"], [{"block": "shot001", "shot": "sh010", "range": [1001, 1099]}])
        self.assertEqual(got["pull"], [{"block": "shot002", "shot": "sh020", "range": [1001, 1077]}])
        self.assertEqual((got["conflicts"], got["create"], got["missing"]), ([], [], []))

class Apply(unittest.TestCase):
    def test_push_and_create_respect_locks(self) -> None:
        prod = _production(sh010=(1001, 1040), sh020=(1001, 1050))
        seq_id = prod["sequences"][0]["id"]
        store.find_shot(prod, seq_id, "sh020")["locked"] = {"by": "tom", "at": "x"}
        done = ws.render_apply(prod, "seq010", [{"shot": "sh010", "range": [1001, 1099]},
                                            {"shot": "sh020", "range": [1001, 1111]}],
                           [{"shot": "sh060", "range": [1001, 1012]}, {"shot": "sh070", "range": [5, 1]}])
        self.assertEqual(done, {"updated": ["sh010"], "created": ["sh060"], "locked": ["sh020"]})
        self.assertEqual(store.find_shot(prod, seq_id, "sh020")["frame_end"], 1050)
        created = store.find_shot(prod, seq_id, "sh060")
        self.assertEqual((created["frame_start"], created["frame_end"], created["origin"]), (1001, 1012, "houdini"))
        self.assertIsNone(store.find_shot(prod, seq_id, "sh070"))

    def test_unknown_sequence_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            ws.render_apply(_production(), "seq999", [], [])


class Routes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "PROJ"
        self.project.mkdir()
        mock.patch("core.paths.get_project_path", return_value=self.project).start()
        self.prod = _production(sh010=(1001, 1040), sh020=(1001, 1050))
        mock.patch("features.production.api.load_production",
                   side_effect=lambda project: self.prod).start()
        self.addCleanup(mock.patch.stopall)
        app = FastAPI()
        app.include_router(work_router.router, prefix="/work")
        self.client = TestClient(app)
        self.ref = {"project": "PROJ", "seq": "seq010", "shot": "", "task": "render"}

    def test_plan_reads_the_blocks_of_the_base_version(self) -> None:
        render = ws.WorkRef(project="PROJ", task="render", seq="seq010")
        folder = ws.work_dir(self.project, render)
        r = ws.reserve_version(folder, render, author="adam", host="PC1", template=True)
        Path(r["scene"]).write_bytes(b"x")
        ws.commit_version(folder, "w000", render_blocks=_blocks(sh010=(1001, 1040), sh020=(1001, 1050)))
        got = self.client.post("/work/render-sync/plan",
                               json={**self.ref, "base_version": "w000",
                                     "blocks": _blocks(sh010=(1001, 1090), sh020=(1001, 1050))}).json()
        self.assertEqual([p["shot"] for p in got["push"]], ["sh010"])

    def test_apply_goes_through_the_production_save(self) -> None:
        saved = []

        async def fake_put(project, payload):
            saved.append(payload.production)
            return {"success": True, "shot_stages": ["seq010_SH010 v002"]}
        with mock.patch("routers.production.put_production", side_effect=fake_put):
            got = self.client.post("/work/render-sync/apply",
                                   json={**self.ref, "push": [{"shot": "sh010", "range": [1001, 1090]}],
                                         "create": [{"shot": "sh030", "range": [1001, 1020]}]}).json()
        self.assertEqual((got["updated"], got["created"]), (["sh010"], ["sh030"]))
        self.assertEqual(got["shot_stages"], ["seq010_SH010 v002"])
        self.assertEqual(len(saved), 1)
        self.assertEqual(ws.production_ranges(saved[0], "seq010")["sh030"], (1001, 1020))


if __name__ == "__main__":
    unittest.main()

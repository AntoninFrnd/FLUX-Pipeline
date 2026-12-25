# ADR 0067: the door of the dispatcher (features/dispatcher/api.py over the flux_dispatcher brick),
# its Tractor backend and the RenderShot planner. The settings and the local backend are tested in the
# brick (bricks/flux_dispatcher/tests). The tractor backend is tested in simulation (render.json
# dry_run) and through to_alf only: nothing reaches a Tractor engine. The pipe config is a temp file,
# never the real config.

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.dispatcher import api, render_shot, tractor_backend
from features.dispatcher.api import DispatchError, DispatchJob, DispatchTask


def _write(path: Path, data: dict) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.pipe = self.tmp / "config" / "dispatcher.json"
        _write(self.pipe, {"backend": "local", "local": {"max_parallel": 2},
                           "programs": {"py": {"local": sys.executable, "tractor": "python"}}})
        self.patch = mock.patch.object(api, "pipe_settings_file", return_value=self.pipe)
        self.patch.start()
        api.dispatcher.cache_clear()

    def tearDown(self) -> None:
        self.patch.stop()
        api.dispatcher.cache_clear()
        shutil.rmtree(self.tmp, ignore_errors=True)


class DoorTest(_Case):
    def test_project_file_overrides_the_pipe_file(self) -> None:
        project = self.tmp / "PROJ"
        _write(project / "_flux_setup" / "dispatcher.json", {"backend": "tractor", "priority": 50})
        cfg = api.effective_config(project)
        self.assertEqual((cfg["backend"], cfg["priority"]), ("tractor", 50))
        self.assertEqual(api.backend_name(None), "local")

    def test_no_flux_root_means_defaults(self) -> None:
        with mock.patch.object(api, "pipe_settings_file", return_value=None):
            self.assertEqual(api.effective_config(None)["backend"], "local")

    def test_local_backend_and_refusals_through_the_door(self) -> None:
        self.assertEqual(api.check_programs(["py"], None), "local")
        self.assertEqual(api.farm_path(self.tmp, None, ""), str(self.tmp))
        with self.assertRaises(DispatchError):
            api.check_programs(["bash"], None)
        with self.assertRaises(DispatchError):
            api.status("local:unknown")
        task = api.task("t", "py", [1, 2.5], None)
        self.assertEqual((task.args, task.cwd), (["1", "2.5"], ""))

class TractorBackendTest(_Case):
    SETTINGS = {"dry_run": True, "tractor_project": "DEMO", "maxactive": 0, "envkeys": ["houdini20"],
                "service_karma": "karma", "service_renderman": "rman"}

    def _job(self, arg: str = "//srv/a.hip") -> DispatchJob:
        return DispatchJob(title="cache SH010", user="ADAM", project="DEMO",
                           tasks=[DispatchTask("t1", "py", ["-c", "x", arg])], record_dir=str(self.tmp / "rec"))

    def test_alf_has_one_task_per_dispatcher_task(self) -> None:
        job = self._job()
        job.tasks.append(DispatchTask("t2", "py", ["two words"]))
        alf = tractor_backend.to_alf(job, [["python", "-c", "x", "//srv/a.hip"], ["python", "two words"]],
                                     self.SETTINGS, strict=True)
        self.assertTrue(alf.startswith("##AlfredToDo 3.0"))
        self.assertIn("-projects {DEMO}", alf)
        self.assertIn("-envkey {houdini20}", alf)
        self.assertEqual(alf.count("RemoteCmd"), 2)
        self.assertIn("{two words}", alf)

    def test_strict_refuses_drive_letters_and_tcl(self) -> None:
        with self.assertRaises(DispatchError):
            tractor_backend.to_alf(self._job(), [["python", "D:/proj/a.hip"]], self.SETTINGS, strict=True)
        tractor_backend.to_alf(self._job(), [["python", "D:/proj/a.hip"]], self.SETTINGS, strict=False)
        with self.assertRaises(DispatchError):
            tractor_backend.to_alf(self._job(), [["python", "[exec rm]"]], self.SETTINGS, strict=False)

    def test_simulated_submit_writes_the_job_and_spools_nothing(self) -> None:
        _write(self.pipe, {"backend": "tractor", "programs": {"py": {"local": sys.executable, "tractor": "python"}}})
        with mock.patch("features.render.api.effective_render_settings", return_value=dict(self.SETTINGS)), \
                mock.patch("features.render.api.call_tractor_bridge") as call:
            res = api.submit(self._job(), None)
            st = api.status(res["job_id"], "DEMO", "ADAM")
        call.assert_not_called()
        self.assertTrue(res["dry_run"])
        self.assertEqual(st["state"], "simulated")
        self.assertTrue(Path(res["files"]["alf"]).is_file())
        self.assertIn('"user": "ADAM"', Path(res["files"]["alf"]).read_text(encoding="utf-8"))

    def test_status_maps_tractor_states(self) -> None:
        job = {"jid": 12, "numTasks": 4, "numDone": 4, "numError": 0, "numActive": 0}
        settings = {**self.SETTINGS, "dry_run": False}
        with mock.patch("features.render.api.effective_render_settings", return_value=settings), \
                mock.patch("features.render.api.call_tractor_bridge", return_value={"jobs": [job]}):
            st = api.status("tractor:12", "DEMO", "ADAM")
        self.assertEqual((st["state"], st["done"], st["total"]), ("done", 4, 4))


class RenderShotPlanTest(_Case):
    def test_the_planner_can_be_imported_first(self) -> None:
        # In a fresh Python: here the door is already loaded, which would hide a circular import.
        command = [sys.executable, "-c", "import features.dispatcher.render_shot"]
        backend = Path(__file__).parents[2]
        result = subprocess.run(command, cwd=backend, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_usd_plan_one_task_per_chunk(self) -> None:
        folder = self.tmp / "PROJ" / "shot"
        usd = folder / "live" / "light_live.usd"
        usd.parent.mkdir(parents=True)
        usd.write_text("#usda 1.0\n", encoding="utf-8")
        frozen = {"usd": str(folder / "v002" / "light_v002.usd"), "frozen": True, "warnings": []}
        with mock.patch("features.render.api.freeze_usd", return_value=frozen), \
                mock.patch.object(render_shot, "_usd_range", return_value=(1001, 1012)):
            job, info = render_shot.plan(project="PROJ", project_path=self.tmp / "PROJ", user="ADAM", usd=str(usd),
                                         renderer="karma", chunk_size=5, dry=True)
        self.assertEqual([t.title for t in job.tasks], ["frames 1001-1005", "frames 1006-1010", "frames 1011-1012"])
        self.assertTrue(all(t.program == "husk" for t in job.tasks))
        args = job.tasks[0].args
        self.assertIn("BRAY_HdKarma", args)
        self.assertTrue(args[-1].endswith("light_v002.usd"))
        self.assertIn("shot/render/v001/light.$F4.exr", args[args.index("--output") + 1].replace("\\", "/"))
        self.assertEqual((info["frames"], info["backend"]), ([1001, 1012], "local"))
        self.assertFalse((folder / "render").exists())     # the plan writes nothing

    def test_missing_range_and_renderer(self) -> None:
        with self.assertRaises(DispatchError):
            render_shot.plan(project="P", project_path=self.tmp, user="A", usd=str(self.tmp / "none.usd"), dry=True)
        with self.assertRaises(DispatchError):
            render_shot.plan(project="P", project_path=self.tmp, user="A", seq="SEQ010", shot="SH010",
                             renderer="arnold", dry=True)


if __name__ == "__main__":
    unittest.main()

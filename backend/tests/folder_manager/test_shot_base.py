# A shot has the same folders whether it was made in the Folder Manager or in Production
# (ADR 0097): the shot, one {step} folder per shot step, its stage. {task} folders only
# when declared.

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.folder_manager import houdini_scene_template as hst
from features.folder_manager import seq_shot_creator as ssc
from core.tokens_store import save_tokens
from flux_naming.constants import DEFAULT_SHOT_STEPS
from flux_naming.tokens import build_default_tokens
from features.production.api import sync_production_to_disk

_NO_HIP = {"ok": False, "error": "test"}
_STEPS = set(DEFAULT_SHOT_STEPS)


def _subdirs(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir() if p.is_dir()}


class ShotBase(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_shotbase_")) / "proj"
        self.project.mkdir()
        self.addCleanup(shutil.rmtree, self.project.parent, True)
        save_tokens(self.project, build_default_tokens())
        patcher = mock.patch.object(ssc, "create_sequence_render_scene_async", return_value=_NO_HIP)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_step_folders_inside_the_shot(self) -> None:
        dirs = ssc.shot_step_dirs(self.project, "010", "0010")
        self.assertEqual({d.name for d in dirs}, _STEPS)
        self.assertTrue(all(d.parent == self.project / "shots" / "010" / "0010" for d in dirs))

    def test_folder_manager_and_production_give_the_same_folders(self) -> None:
        with mock.patch.object(ssc, "_write_shot_stage") as write_stage:
            fm = ssc.create_shot(self.project, 1, 10)
        write_stage.assert_called_once_with(self.project, "001", "0010")
        production = {"sequences": [{"id": "s1", "name": "001"}],
                      "shots": [{"seq_id": "s1", "name": "0020", "tasks": []}]}
        sync_production_to_disk(self.project, production)
        prod = self.project / "shots" / "001" / "0020"
        self.assertEqual(_subdirs(fm), _STEPS)
        self.assertEqual(_subdirs(fm), _subdirs(prod))

    def test_task_folders_only_when_declared(self) -> None:
        ssc.update_sequence(self.project, 1, [{"number": 10, "steps": [
            {"step": "anim", "tasks": ["blocking"]}, {"step": "paint", "tasks": ["x"]}]}])
        shot = self.project / "shots" / "001" / "0010"
        self.assertEqual(_subdirs(shot / "anim"), {"blocking"})
        self.assertEqual(_subdirs(shot / "layout"), set())
        self.assertFalse((shot / "paint").exists())          # not a shot step of the project

    def test_an_existing_shot_gets_the_base_without_losing_anything(self) -> None:
        shot = self.project / "shots" / "001" / "0010"
        (shot / "anim" / "blocking").mkdir(parents=True)
        (shot / "anim" / "blocking" / "keep.txt").write_text("keep", encoding="utf-8")
        created = ssc.ensure_shot_base(self.project, "001", "0010")
        self.assertEqual({p.name for p in created}, _STEPS - {"anim"})
        self.assertEqual((shot / "anim" / "blocking" / "keep.txt").read_text(encoding="utf-8"), "keep")
        self.assertEqual(ssc.ensure_shot_base(self.project, "001", "0010"), [])


class ShotHipScene(unittest.TestCase):
    """The per-shot .hip was never written: hython loaded the .hipnc seed first, which
    made a commercial session non commercial and its .hip save fail (2026-09-19)."""

    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="flux_shothip_"))
        self.shot = self.project / "shot" / "SEQ001" / "SHOT010"
        self.shot.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.project, ignore_errors=True)

    def test_built_from_an_empty_scene_with_the_licence_extension(self) -> None:
        script = hst._gen_script(None, "C:/p/SEQ001_SHOT010_light", "flux_shot",
                                 {"project": "PROJ", "seq": "SEQ001", "shot": "SHOT010"})
        compile(script, "gen", "exec")
        self.assertIn("'flux_shot'", script)
        self.assertIn("'shot': 'SHOT010'", script)
        self.assertIn('createNode("lopnet", "stage")', script)
        self.assertIn("hou.hipFile.clear(", script)
        self.assertIn("licenseCategory()", script)
        self.assertIn("'C:/p/SEQ001_SHOT010_light' + _ext", script)

    def test_a_hipnc_template_is_never_loaded(self) -> None:
        tpl = self.project / "template"
        tpl.mkdir()
        (tpl / "flux_template_shot.hipnc").write_bytes(b"x")
        self.assertIsNone(hst.loadable_template(self.project, hst._SHOT_TEMPLATE_NAMES))
        (tpl / "flux_template_shot.hip").write_bytes(b"x")
        self.assertEqual(hst.loadable_template(self.project, hst._SHOT_TEMPLATE_NAMES),
                         tpl / "flux_template_shot.hip")

    def test_an_existing_scene_of_any_licence_is_kept(self) -> None:
        light = self.shot / "usd" / "lighting"
        light.mkdir(parents=True)
        (light / "SEQ001_SHOT010_light.hipnc").write_bytes(b"artist")
        with mock.patch.object(hst, "_run_offline") as run:
            res = hst.create_shot_hip_scene(self.shot, "SEQ001", "SHOT010")
        run.assert_not_called()
        self.assertTrue(res["ok"])
        self.assertTrue(res["path"].endswith("SEQ001_SHOT010_light.hipnc"))

    def test_the_saved_path_comes_from_hython(self) -> None:
        with mock.patch.object(hst, "_run_offline",
                               return_value={"ok": True, "path": "X/SEQ001_SHOT010_light.hip"}) as run:
            res = hst.create_shot_hip_scene(self.shot, "SEQ001", "SHOT010")
        self.assertEqual(res["created"], ["X/SEQ001_SHOT010_light.hip"])
        self.assertIn("hou.hipFile.clear(", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()

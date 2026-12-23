# ADR 0036 / 0037: default render scene of a sequence, made by hython from the maintainer's render
# scene (resources/scenes/houdini/flux_template_sequence_render.hip). hython is faked:
# the tests check the plan (the shots of the sequence, at least 3 blocks, project
# resolution), the generated script (template loaded, FLUX Sequence on top, blocks grown,
# one render chain + FLUX Render + ROP per block), that an existing scene is never
# overwritten and that a new sequence (no shot yet) gets the template's 3 blocks.

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.folder_manager import api as hr
from flux_folders.core.scene_scripts import SESSION_SOURCE, render_scene_script
from flux_folders.services.projects import SEED_NAME
from flux_folders.services.render_scenes import TEMPLATE_PRESET_ID


class RenderScene(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name) / "PROJ"
        self.project.mkdir()
        (self.project / "project.json").write_text(json.dumps(
            {"project_id": "x", "fps": 25, "resolution": [2048, 858]}), encoding="utf-8")
        self.shots = [("seq001", "shot010"), ("seq001", "shot020"), ("seq002", "shot010")]
        staged = [{"seq": "seq001", "shot": "shot010", "range": [1001, 1048], "fps": 24.0}]
        self.patches = [
            mock.patch("core.tokens_store.shot_keys", return_value=self.shots),
            mock.patch("features.usd_assembler.shot_light.list_stage_shots", return_value=staged),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_plan_lists_the_shots_of_the_sequence_with_the_project_resolution(self) -> None:
        plan = hr.build_plan(self.project, "seq001")
        self.assertEqual(plan["seq"], "seq001")
        self.assertEqual(plan["resolution"], [2048, 858])
        self.assertEqual(plan["fps"], 25)
        self.assertEqual([s["shot"] for s in plan["shots"]], ["shot010", "shot020"])
        by_name = {s["shot"]: s for s in plan["shots"]}
        self.assertEqual(by_name["shot010"]["range"], [1001, 1048])
        self.assertFalse(by_name["shot020"]["has_stage"])
        self.assertEqual(plan["blocks"], 3)                           # the template's 3 blocks
        self.assertTrue(Path(plan["template"]).is_file())             # the maintainer's scene is shipped
        self.assertEqual(plan["required"], ["flux_render", "flux_sequence", "flux_shot"])
        self.assertEqual(plan["required_parms"], {"flux_shot": "content"})       # FLUX Shot Import
        self.assertEqual(hr.render_scene_base(self.project, "seq001"),
                         self.project / "shots" / "seq001" / "seq001_render")  # ADR 0038 / 0097

    def test_only_commercial_scenes_are_shipped(self) -> None:
        # Opening a .hipnc makes the whole Houdini session save non-commercial files.
        self.assertTrue((hr.HOUDINI_RESOURCES / SEED_NAME).is_file())
        self.assertEqual(list(hr.HOUDINI_RESOURCES.rglob("*.hipnc")), [])

    def test_script_loads_the_template_and_grows_the_shot_blocks(self) -> None:
        script = render_scene_script(hr.build_plan(self.project, "seq001"), "C:/p/seq001_render")
        compile(script, "render_scene", "exec")                       # valid Python for hython
        for needle in ("hou.hipFile.load", 'hou.setFps(plan["fps"]', 'createNode("flux_sequence"', 'structure.setInput(0, top)',
                       'ns["grow_to"]', "reconstruis les HDA", "hou.setSessionModuleSource",
                       'plan["template_seq"]'):
            self.assertIn(needle, script, needle)
        self.assertNotIn("hipFile.clear", script)                      # the maintainer's scene, not a new one
        from dcc.houdini.hda import flux_sequence_hda
        module = flux_sequence_hda.MODULE_FUNCTIONS
        compile(module, "sequence", "exec")
        for fn in ("def grow_to", "def clone_shot", "def ensure_render_chain", "def link_rop",
                   "def grow_box", "setBounds", 'createNode("flux_render"'):
            self.assertIn(fn, module)
        self.assertNotIn(".destroy()", module)                         # never deletes a shot block

    def test_an_existing_scene_is_never_overwritten(self) -> None:
        base = hr.render_scene_base(self.project, "seq001")
        base.parent.mkdir(parents=True)
        base.with_suffix(".hipnc").write_text("artist work", encoding="utf-8")
        with mock.patch.object(hr, "run_hython") as run:
            res = hr.create_sequence_render_scene(self.project, "seq001")
        run.assert_not_called()
        self.assertEqual((res["ok"], res["created"]), (True, False))
        self.assertEqual(base.with_suffix(".hipnc").read_text(encoding="utf-8"), "artist work")

    def test_generation_reports_the_shots_without_stage(self) -> None:
        done = {"ok": True, "path": "C:/p/seq001_render.hip", "shots": ["shot010", "shot020"]}
        with mock.patch.object(hr, "run_hython", return_value=done) as run:
            res = hr.create_sequence_render_scene(self.project, "seq001")
        self.assertIn("seq001_render", run.call_args.args[0])
        self.assertTrue(res["created"])
        self.assertNotIn("shot010", res["without_stage"])             # the only staged shot
        self.assertIn("shot020", res["without_stage"])

    def test_a_new_sequence_gets_the_template_blocks(self) -> None:
        plan = hr.build_plan(self.project, "seq404")
        self.assertEqual((plan["shots"], plan["blocks"]), ([], 3))
        done = {"ok": True, "path": "C:/p/seq404_render.hip", "shots": [1, 2, 3]}
        with mock.patch.object(hr, "run_hython", return_value=done) as run:
            self.assertTrue(hr.create_sequence_render_scene(self.project, "seq404")["created"])
        run.assert_called_once()

    def test_the_scene_opens_on_stage(self) -> None:
        compile(SESSION_SOURCE, "session", "exec")
        self.assertIn('pane.setPwd(stage)', SESSION_SOURCE)
        self.assertIn("hou.isUIAvailable()", SESSION_SOURCE)      # nothing in hython

    def test_one_builtin_preset_per_sequence_for_the_new_scene_menu(self) -> None:
        base = hr.render_scene_base(self.project, "seq002")
        base.parent.mkdir(parents=True)
        base.with_suffix(".hip").write_text("x", encoding="utf-8")
        presets = hr.builtin_presets(self.project)
        self.assertEqual(presets[0]["id"], TEMPLATE_PRESET_ID)              # the template itself
        self.assertTrue(presets[0]["exists"])
        presets = presets[1:]
        self.assertEqual([p["id"] for p in presets],
                         [hr.BUILTIN_PREFIX + "seq001", hr.BUILTIN_PREFIX + "seq002"])
        for p in presets:
            self.assertEqual((p["task"], p["soft"], p["builtin"]), ("seq", "houdini", True))
            self.assertTrue(p["file"])                          # the launcher lists linked presets only
        self.assertEqual([p["exists"] for p in presets], [False, True])
        self.assertEqual(presets[1]["file"], "seq002_render.hip")

    def test_opening_a_builtin_preset_builds_then_opens_a_copy(self) -> None:
        original = hr.render_scene_base(self.project, "seq001").with_suffix(".hipnc")

        def build(script: str) -> dict[str, object]:
            original.parent.mkdir(parents=True, exist_ok=True)
            original.write_text("scene", encoding="utf-8")
            return {"ok": True, "path": str(original), "shots": ["shot010"]}

        with mock.patch.object(hr, "run_hython", side_effect=build) as run:
            built = hr.open_builtin_preset(self.project, hr.BUILTIN_PREFIX + "seq001")
            again = hr.open_builtin_preset(self.project, hr.BUILTIN_PREFIX + "seq001")
        run.assert_called_once()
        self.assertEqual((built["created"], again["created"]), (True, False))
        for opened in (built, again):
            copy = Path(opened["path"])
            self.assertNotEqual(copy, original)
            self.assertEqual((copy.parent, copy.suffix), (original.parent, ".hipnc"))    # $HIP/render unchanged
            copy.write_text("artist work", encoding="utf-8")
        self.assertEqual(original.read_text(encoding="utf-8"), "scene")
        self.assertEqual(hr.find_render_scene(self.project, "seq001"), original)         # a copy is never taken for it
        self.assertFalse(hr.open_builtin_preset(self.project, "preset_1")["ok"])
        copy = hr.open_builtin_preset(self.project, TEMPLATE_PRESET_ID)   # a copy, never the template
        self.assertTrue(copy["ok"])
        self.assertNotEqual(Path(copy["path"]), hr.RENDER_TEMPLATE)


if __name__ == "__main__":
    unittest.main()

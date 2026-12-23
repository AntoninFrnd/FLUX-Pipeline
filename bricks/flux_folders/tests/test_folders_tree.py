"""flux_folders alone: projects, assets, sequences, shots and render scenes over an in-memory tokens store."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_folders import Assets, ProjectConfigs, Projects, RenderScenes, Sequences
from flux_folders.infrastructure.standalone import SetupFolder
from flux_naming.tokens import build_default_tokens


class _Tokens:
    def __init__(self):
        self.documents = {}

    def load(self, project_path):
        return self.documents.setdefault(str(project_path), build_default_tokens())

    def save(self, project_path, tokens):
        self.documents[str(project_path)] = tokens
        return True

    def add(self, project_path, section, value, attach=None):
        tokens = self.load(project_path)
        current = tokens.get(section)
        if isinstance(current, list):
            if value not in current:
                current.append(value)
        else:
            tokens.setdefault(section, {})[value] = {} if attach is None and section == "shot" else attach
        return True

    def shot_keys(self, project_path):
        return [tuple(key.split("/", 1)) for key in self.load(project_path).get("shot", {})]


class _Hdas:
    def build_code(self, module, hda_path):
        return f"build {module} {hda_path}"

    def module_functions(self, module):
        return f"functions {module}"


class TreeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tokens = _Tokens()
        self.started = []
        self.sequences = Sequences(self.tokens, lambda p, seq: self.started.append(seq))

    def test_a_new_project_has_its_tree_tokens_config_and_beauty_preset(self):
        configs = ProjectConfigs(SetupFolder(), lambda: None)
        projects = Projects(self.root, self.tokens, configs, self.root / "no_seed", lambda: ["FLUX_BEAUTY_MAPS", "X"])
        project = projects.create("Mon Projet")
        self.assertEqual(project.name, "monProjet")
        self.assertTrue((project / "shots").is_dir() and (project / "template").is_dir())
        self.assertEqual(configs.read(project)["texturing"]["painter_presets"], ["FLUX_BEAUTY_MAPS"])
        self.assertTrue(projects.exists("mon projet"))
        self.assertEqual(projects.names(), ["monProjet"])
        with self.assertRaises(FileExistsError):
            projects.create("monProjet")

    def test_assets_refuse_case_clashes_and_heal_from_disk(self):
        assets = Assets(self.tokens)
        type_ = self.tokens.load(self.root)["type"][0]
        assets.create(self.root, type_, "oldTree")
        with self.assertRaises(ValueError):
            assets.create(self.root, type_, "oldtree")
        (self.root / "shots" / "010" / "0020").mkdir(parents=True)
        self.assertEqual(assets.heal_from_disk(self.root), 2)
        self.assertEqual(assets.names(self.root, type_), ["oldTree"])

    def test_a_new_asset_or_shot_is_an_empty_folder_and_a_sequence_gets_one_render_scene(self):
        type_ = self.tokens.load(self.root)["type"][0]
        asset = Assets(self.tokens).create(self.root, type_, "crate")
        shot = self.sequences.create_shot(self.root, 10, 20)
        self.assertEqual(shot.relative_to(self.root).as_posix(), "shots/010/0020")
        self.assertEqual((list(asset.iterdir()), list(shot.iterdir())), ([], []))
        counts = {}
        self.sequences.update_sequence(self.root, 30, [{"number": 1}], counts=counts)
        self.assertEqual(counts, {"sequences": 1, "shots": 1})
        self.assertEqual(self.started, ["030"])
        self.assertEqual(self.sequences.shots(self.root, 10), ["010/0020"])
        with self.assertRaises(FileExistsError):
            self.sequences.create_sequence(self.root, 10)


class RenderScenesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tokens = _Tokens()
        self.tokens.add(self.root, "seq", "010")
        self.tokens.add(self.root, "shot", "010/0010")
        self.scripts = []

    def _scenes(self, result):
        def run(script):
            self.scripts.append(script)
            return result

        stage = [{"seq": "010", "shot": "0010", "range": [1001, 1100], "fps": 24}]
        return RenderScenes(
            self.tokens, lambda p: [2048, 858], lambda p: 25, lambda p: stage, _Hdas(), run, self.root / "tpl.hip"
        )

    def test_plan_carries_shots_blocks_and_builders(self):
        plan = self._scenes({"ok": True}).build_plan(self.root, "010")
        self.assertEqual((plan["blocks"], plan["resolution"], plan["fps"]), (3, [2048, 858], 25))
        self.assertTrue(plan["shots"][0]["has_stage"])
        self.assertIn("flux_shot_switch_hda", plan["builders"]["flux_shot"])

    def test_create_runs_hython_once_then_finds_the_scene(self):
        scenes = self._scenes({"ok": True, "path": "x.hip", "shots": [1, 2, 3]})
        self.assertTrue(scenes.create(self.root, "010")["created"])
        scene = scenes.base(self.root, "010").with_suffix(".hipnc")
        scene.parent.mkdir(parents=True)
        scene.write_text("", encoding="utf-8")
        self.assertFalse(scenes.create(self.root, "010")["created"])
        self.assertEqual(len(self.scripts), 1)
        presets = scenes.builtin_presets(self.root)
        self.assertEqual([preset["exists"] for preset in presets], [False, True])

    def test_a_failed_hython_run_is_reported(self):
        result = self._scenes({"ok": False, "error": "hython not found"}).create(self.root, "010")
        self.assertEqual(result, {"ok": False, "error": "hython not found"})


if __name__ == "__main__":
    unittest.main()

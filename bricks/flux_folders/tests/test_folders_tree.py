"""flux_folders alone: projects, assets, sequences and shots over an in-memory tokens store."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_folders import Assets, ProjectConfigs, Projects, Sequences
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


class TreeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.tokens = _Tokens()
        self.sequences = Sequences(self.tokens)

    def test_a_new_project_has_its_tree_tokens_config_and_beauty_preset(self):
        configs = ProjectConfigs(SetupFolder(), lambda: None)
        projects = Projects(self.root, self.tokens, configs, self.root / "no_seed", lambda: ["FLUX_BEAUTY_MAPS", "X"])
        project = projects.create("Mon Projet")
        self.assertEqual(project.name, "monProjet")
        self.assertTrue((project / "shots").is_dir() and (project / "template").is_dir())
        self.assertEqual(list((project / "assets").iterdir()), [], "a type folder is born with its first asset")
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
        with self.assertRaises(ValueError):
            assets.create(self.root, type_, "3dLogo")
        (self.root / "shots" / "010" / "0020").mkdir(parents=True)
        self.assertEqual(assets.heal_from_disk(self.root), 2)
        self.assertEqual(assets.names(self.root, type_), ["oldTree"])

    def test_a_new_asset_or_shot_is_an_empty_folder_and_counts_are_reported(self):
        type_ = self.tokens.load(self.root)["type"][0]
        asset = Assets(self.tokens).create(self.root, type_, "crate")
        shot = self.sequences.create_shot(self.root, 10, 20)
        self.assertEqual(shot.relative_to(self.root).as_posix(), "shots/010/0020")
        self.assertEqual((list(asset.iterdir()), list(shot.iterdir())), ([], []))
        counts = {}
        self.sequences.update_sequence(self.root, 30, [{"number": 1}], counts=counts)
        self.assertEqual(counts, {"sequences": 1, "shots": 1})
        self.assertEqual(self.sequences.shots(self.root, 10), ["010/0020"])
        with self.assertRaises(FileExistsError):
            self.sequences.create_sequence(self.root, 10)


if __name__ == "__main__":
    unittest.main()

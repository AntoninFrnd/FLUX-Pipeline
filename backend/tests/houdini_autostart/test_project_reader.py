"""What the nodes of Houdini read alone in a project: episodes, half-written files, content of a USD file."""

from __future__ import annotations

from pathlib import Path

from dcc.houdini.hda import project_reader
from features.importer.usd_probe import probe_usd, reference_prim_path
from tests.houdini_autostart._hda_node import NodeTestCase

CHARACTER = """#usda 1.0
(
    defaultPrim = "hero"
)

def SkelRoot "hero" (
    kind = "component"
)
{
    def Skeleton "Skeleton"
    {
    }
}
"""
DECOR = '#usda 1.0\n(\n    defaultPrim = "park"\n)\n\ndef Xform "park" (\n    kind = "assembly"\n)\n{\n}\n'
LOOSE_SKELETON = '#usda 1.0\n\ndef Skeleton "rig"\n{\n}\n'
SHOT = "#usda 1.0\n(\n    startTimeCode = 1001\n    endTimeCode = 1050\n    framesPerSecond = 25\n)\n"


class ProjectReaderTests(NodeTestCase):
    def test_episodes_are_the_ones_of_the_project(self) -> None:
        self.file("_flux_setup/tokens.json", '{"ep": ["001"]}')
        self.file("shots/001/010/0020/anim/animation/main/v001/a_v001.abc")
        self.file("shots/020/0010/anim/animation/main/v001/b_v001.abc")
        shot = {"kind": "shot"}
        self.assertEqual(project_reader.choices(self.project, shot, "ep"), ["001"])
        self.assertEqual(project_reader.choices(self.project, shot, "seq"), ["020"])
        self.assertEqual(project_reader.choices(self.project, {**shot, "ep": "001"}, "seq"), ["010"])

    def test_the_folders_of_flux_are_no_choice(self) -> None:
        for folder in ("usd", "work", "geo/modeling/main/v001"):
            self.file(f"assets/char/hero/{folder}/x_v001.usda")
        hero = {"type": "char", "name": "hero"}
        self.assertEqual(project_reader.choices(self.project, hero, "step"), ["geo"])
        self.assertEqual(project_reader.choices(self.project, {"type": "char"}, "step"), [])

    def test_a_file_being_written_is_not_loaded(self) -> None:
        main = "assets/char/hero/geo/modeling/main"
        entity = {"type": "char", "name": "hero", "step": "geo", "task": "modeling", "variant": "main"}
        self.file(f"{main}/v001/~flux_tmp_hero_v001.usda")
        self.file(f"{main}/v001/hero_v001.flux.json")
        self.assertEqual(project_reader.versions(self.project, entity), [])
        self.assertIsNone(project_reader.published_file(self.project, entity, "v001"))

    def test_a_shot_of_an_episode_is_listed(self) -> None:
        self.file("shots/001/010/0020/usd/shot_001_010_0020.usda")
        self.assertEqual([item["key"] for item in project_reader.assembled_files(self.project)], ["shot:010/0020"])

    def test_the_projects_are_beside_the_open_one_without_flux(self) -> None:
        self.assertEqual(project_reader.projects_folder("", str(self.project)), self.projects)
        self.assertIsNone(project_reader.projects_folder("", ""))
        self.assertEqual(project_reader.subfolders(self.projects), ["proj"])

    def test_the_content_of_a_usd_file_is_the_one_flux_reads(self) -> None:
        contents = {}
        for name, text in {"hero": CHARACTER, "park": DECOR, "rig": LOOSE_SKELETON}.items():
            file = self.file(f"{name}.usda", text)
            probed = probe_usd(file)
            contents[name] = project_reader.usd_content(file)
            self.assertEqual(contents[name], (bool(probed["has_skel"]), reference_prim_path(probed)))
        self.assertEqual(contents["hero"], (True, "/assets/hero"))
        self.assertEqual(contents["park"], (False, "/sets/park"))
        self.assertEqual(project_reader.usd_content("cache.abc"), (False, ""))
        self.assertEqual(project_reader.usd_content(self.file("bad.usda", "not usd")), (False, ""))

    def test_the_range_of_a_shot_is_read_again(self) -> None:
        file = self.file("shot.usda", SHOT)
        self.assertEqual(project_reader.shot_timing(file), ((1001, 1050), 25.0))
        Path(file).write_text(SHOT.replace("1050", "1080"), encoding="utf-8")
        self.assertEqual(project_reader.shot_timing(file), ((1001, 1080), 25.0))
        self.assertEqual(project_reader.shot_timing(self.file("none.usda")), (None, 24.0))
        self.assertEqual(project_reader.shot_timing(self.file("broken.usda", "#usda 1.0\ndef {")), (None, 24.0))

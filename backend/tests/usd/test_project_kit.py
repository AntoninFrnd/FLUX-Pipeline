"""A project goes on without FLUX: published and assembled with the scripts of its own kit, in a bare Python."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core.publish_store import live_lock, live_pointer
from features.usd.project_kit import write_project_kit
from pxr import Usd

from tests.usd._project import model, rig

MODEL_NAME = "demo_char_hero_geo_modeling_main"
RIG_NAME = "demo_char_hero_rig_rigging_main"
LIGHT = """#usda 1.0
def DomeLight "sky"
{
    asset inputs:texture:file = @./sky.exr@
}
"""


class ProjectKit(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / "demo"
        self.asset = self.project / "assets" / "char" / "hero"
        self.built_nodes = self.project.parent / "built_nodes"
        self.built_nodes.mkdir()
        (self.built_nodes / "flux_shot.hda").write_bytes(b"shot node")
        (self.built_nodes / "flux_work.hda").write_bytes(b"asks FLUX")
        self.kit = write_project_kit(self.project, self.built_nodes)
        self.scripts = self.kit / "scripts"

    def run_kit(self, *arguments: object) -> subprocess.CompletedProcess[str]:
        """A script of the kit, in a Python that knows nothing of FLUX."""
        bare = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
        command = [sys.executable, *map(str, arguments)]
        return subprocess.run(command, cwd=self.scripts, env=bare, capture_output=True, text=True, check=False)

    def publish(self, text: str, folder: Path, name: str, department: str) -> subprocess.CompletedProcess[str]:
        export = self.project.parent / "export.usda"
        export.write_text(text, encoding="utf-8")
        return self.run_kit(
            "publish.py", export, folder, "--name", name, "--department", department, "--prim", "hero", "--fps", 25
        )

    def test_nothing_in_the_kit_needs_flux(self) -> None:
        for file in self.scripts.rglob("*.py"):
            imported: set[str] = set()
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    imported.add((node.module or "").split(".")[0])
                elif isinstance(node, ast.Import):
                    imported.update(alias.name.split(".")[0] for alias in node.names)
            allowed = {"pxr", "flux_usd", *sys.stdlib_module_names}
            self.assertEqual(imported - allowed, set(), file)

    def test_an_asset_is_published_and_assembled_with_the_kit_only(self) -> None:
        body = self.asset / "geo" / "modeling" / "main"
        skin = self.asset / "rig" / "rigging" / "main"
        for text, folder, name, department in (
            (model(), body, MODEL_NAME, "model"),
            (rig(), skin, RIG_NAME, "rig"),
            (model(), body, "", "model"),
        ):
            done = self.publish(text, folder, name, department)
            self.assertEqual(done.returncode, 0, done.stderr)

        plan = {
            "name": "hero",
            "file_stem": "asset_hero",
            "geometry": f"geo/modeling/main/live/{MODEL_NAME}_live.usda",
            "rig": f"rig/rigging/main/live/{RIG_NAME}_live.usda",
        }
        (self.asset / "hero.json").write_text(json.dumps(plan), encoding="utf-8")
        built = self.run_kit("-m", "flux_usd", "build-component", self.asset / "hero.json", self.asset / "usd")
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)

        stage = Usd.Stage.Open(str(self.asset / "usd" / "asset_hero.usda"))
        self.assertEqual(stage.GetDefaultPrim().GetName(), "hero")
        read = " ".join(layer.realPath for layer in stage.GetUsedLayers())
        self.assertIn(f"{MODEL_NAME}_v002", read)
        self.assertIn(f"{RIG_NAME}_v001", read)

    def test_flux_reads_and_locks_what_the_kit_published(self) -> None:
        folder = self.asset / "geo" / "modeling" / "main"
        self.publish(model(), folder, MODEL_NAME, "model")

        live = live_pointer.read_live(folder, MODEL_NAME, ".usda")
        self.assertIsNotNone(live)
        self.assertEqual((live["version"], live["origin"].name), ("v001", f"{MODEL_NAME}_v001.usda"))

        live_lock.lock_live(folder, MODEL_NAME, "v001", by="adam", reason="approved")
        second = self.publish(model(), folder, "", "model")
        self.assertIn("locked on v001", second.stdout)
        self.assertEqual(live_pointer.read_live(folder, MODEL_NAME, ".usda")["version"], "v001")

    def test_a_wrong_file_is_refused_and_leaves_no_version(self) -> None:
        folder = self.asset / "geo" / "modeling" / "main"
        refused = self.publish("#usda 1.0\n", folder, MODEL_NAME, "model")

        self.assertEqual(refused.returncode, 1)
        self.assertIn("Not published", refused.stderr)
        self.assertEqual(list(folder.iterdir()), [])

    def test_another_file_is_copied_as_it_is(self) -> None:
        cache = self.project.parent / "cache.abc"
        cache.write_bytes(b"points")
        folder = self.asset / "geo" / "modeling" / "main"

        done = self.run_kit("publish.py", cache, folder, "--name", MODEL_NAME)

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((folder / "live" / f"{MODEL_NAME}_live.abc").read_bytes(), b"points")
        self.assertEqual(live_pointer.read_live(folder, MODEL_NAME, ".abc")["version"], "v001")

    def test_a_usd_of_a_shot_keeps_all_it_holds_and_its_paths_follow(self) -> None:
        export = self.project / "work" / "light.usda"
        export.parent.mkdir()
        (export.parent / "sky.exr").write_bytes(b"image")
        export.write_text(LIGHT, encoding="utf-8")
        folder = self.project / "shots" / "010" / "0020" / "light" / "light" / "main"

        done = self.run_kit("publish.py", export, folder, "--name", "demo_light")

        self.assertEqual(done.returncode, 0, done.stderr)
        stage = Usd.Stage.Open(str(folder / "live" / "demo_light_live.usda"))
        texture = stage.GetPrimAtPath("/sky").GetAttribute("inputs:texture:file").Get()
        self.assertEqual(Path(texture.resolvedPath).read_bytes(), b"image")

    def test_numbered_images_are_one_publish(self) -> None:
        folder = self.project / "shots" / "010" / "0020" / "render" / "beauty" / "main"
        rendered = self.project.parent / "rendered"
        # The second one is rendered straight into its version folder.
        for images in (rendered, folder / "v002"):
            images.mkdir(parents=True)
            for frame in (1001, 1002):
                (images / f"plan.{frame}.exr").write_bytes(b"image")

        copied = self.run_kit("publish.py", rendered, folder, "--name", "demo_beauty")
        in_place = self.run_kit("publish.py", folder / "v002", folder)

        self.assertEqual((copied.returncode, in_place.returncode), (0, 0), copied.stderr + in_place.stderr)
        self.assertTrue((folder / "v003" / "demo_beauty.1002.exr").is_file())
        self.assertEqual(live_pointer.read_live(folder, "demo_beauty", ".exr")["version"], "v002")
        note = json.loads((folder / "live" / "demo_beauty_live.exr.link").read_text(encoding="utf-8"))
        self.assertEqual((note["target"], note["pattern"]), ("../v002/", "plan.$F4.exr"))

    def test_only_the_nodes_that_work_without_flux_are_in_the_kit(self) -> None:
        nodes = [file.name for file in (self.kit / "houdini" / "otls").iterdir()]

        self.assertEqual(nodes, ["flux_shot.hda"])

    def test_writing_the_kit_again_keeps_what_somebody_added(self) -> None:
        mine = self.scripts / "mine.py"
        mine.write_text("", encoding="utf-8")

        write_project_kit(self.project, self.built_nodes)

        self.assertTrue(mine.is_file())


if __name__ == "__main__":
    unittest.main()

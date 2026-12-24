"""What the FLUX window lists for an asset and a shot, read on a real folder."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from features.importer.entity_files import find_entity_files

HERO = {"type": "char", "name": "hero"}
SHOT = {"seq": "010", "shot": "0020"}
MAYA = (".usda", ".usd", ".abc", ".ma")


class EntityFilesTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)

    def write(self, path: str, text: str = "x") -> None:
        file = self.project / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def test_usd_and_classic_formats_of_one_task(self) -> None:
        geo = "assets/char/hero/geo/modeling/main"
        base = "demo_char_hero_geo_modeling_main"
        for version in ("v001", "v002", "live"):
            self.write(f"{geo}/{version}/{base}_{version}.usd")
        self.write(f"{geo}/v001/{base}_v001.abc")
        self.write(f"{geo}/v001/{base}_v001.bgeo.sc")
        self.write("assets/char/hero/usd/asset_hero.usda")

        files = find_entity_files(self.project, HERO, MAYA)

        self.assertEqual(files.assembled, "assets/char/hero/usd/asset_hero.usda")
        (product,) = files.products
        self.assertEqual((product.step, product.task, product.variant), ("geo", "modeling", "main"))
        self.assertEqual(list(product.formats), ["usd", "abc"])
        self.assertEqual(list(product.formats["usd"]), ["live", "v002", "v001"])
        self.assertEqual(product.formats["abc"], {"v001": f"{geo}/v001/{base}_v001.abc"})

    def test_a_shot_has_one_line_per_element(self) -> None:
        anim = "shots/010/0020/anim/blocking/main/live/demo_sq010_sh0020_anim_blocking_main_live"
        self.write(f"{anim}_hero01.usd")
        self.write(f"{anim}_hero02.usd")

        products = find_entity_files(self.project, SHOT, MAYA).products

        self.assertEqual([product.element for product in products], ["hero01", "hero02"])

    def test_a_live_link_gives_the_file_it_names(self) -> None:
        fx = "shots/010/0020/fx/fx/main"
        base = "demo_sq010_sh0020_fx_fx_main"
        for frame in ("1001", "1002"):
            self.write(f"{fx}/v001/{base}_v001.{frame}.bgeo.sc")
        self.write(f"{fx}/live/{base}_live.bgeo.sc.link", json.dumps({"target": f"../v001/{base}_v001.1001.bgeo.sc"}))

        (product,) = find_entity_files(self.project, SHOT, (".bgeo.sc",)).products

        first_frame = f"{fx}/v001/{base}_v001.1001.bgeo.sc"
        self.assertEqual(product.formats, {"bgeo.sc": {"live": first_frame, "v001": first_frame}})

    def test_nothing_published(self) -> None:
        files = find_entity_files(self.project, HERO, MAYA)
        self.assertEqual((files.assembled, files.products), ("", []))


if __name__ == "__main__":
    unittest.main()

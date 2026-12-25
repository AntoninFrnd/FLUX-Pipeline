"""Retiring a variant of an asset from the Assembly tab, without a new publish."""

from __future__ import annotations

import unittest

from features.usd.asset_component import assemble_asset
from features.usd.decor_edit import asset_choices
from pxr import Usd

from tests.usd import test_assembly_view
from tests.usd._project import export, rig


def model(points=3):
    """A body with a clean and a damaged shape, the clean one by default."""
    corners = ", ".join(f"({index}, {index % 2}, 0)" for index in range(points))
    mesh = (
        f'def Mesh "body" {{\nint[] faceVertexCounts = [{points}]\nint[] faceVertexIndices = {list(range(points))}\n'
        f"point3f[] points = [{corners}]\n}}"
    )
    text = export(f'variantSet "model" = {{\n"clean" {{\n{mesh}\n}}\n"damaged" {{\n{mesh}\n}}\n}}')
    choices = '(\nvariants = {\nstring model = "clean"\n}\nprepend variantSets = "model"\n)'
    return text.replace('def Xform "hero" {', f'def Xform "hero" {choices} {{')


class RetireVariantTests(test_assembly_view.AssemblyTestCase):
    ADDRESS = "/usd-assembly/demo/asset/hero/variants"

    def setUp(self):
        super().setUp()
        self.set_role(True)
        self.publish("model", model())
        assemble_asset(self.project, "hero")

    def variants(self):
        return {one["name"]: (one["is_default"], one["retired"]) for one in self.client.get(self.ADDRESS).json()}

    def retire(self, name, retired=True, status=200):
        response = self.client.post(self.ADDRESS, json={"set": "model", "name": name, "retired": retired})
        self.assertEqual(response.status_code, status, response.text)

    def test_retired_then_offered_again(self):
        self.assertEqual(self.variants(), {"clean": (True, ""), "damaged": (False, "")})
        self.retire("damaged")
        self.assertEqual(self.variants(), {"clean": (True, ""), "damaged": (False, "flux")})
        self.assertEqual(asset_choices(self.project, "hero"), {"model": ["clean"]})
        self.retire("damaged", retired=False)
        self.assertEqual(asset_choices(self.project, "hero"), {"model": ["clean", "damaged"]})

    def test_a_shot_that_picked_it_still_loads_it(self):
        self.retire("damaged")
        stage = Usd.Stage.Open(str(self.project / "assets/char/hero/usd/asset_hero.usda"))
        stage.GetDefaultPrim().GetVariantSet("model").SetVariantSelection("damaged")
        self.assertTrue(stage.GetPrimAtPath("/hero/body"))

    def test_the_next_publish_keeps_it_retired(self):
        self.retire("damaged")
        self.publish("model", model(points=4))
        assemble_asset(self.project, "hero")
        self.assertEqual(asset_choices(self.project, "hero"), {"model": ["clean"]})

    def test_live_versions_shown_by_choice_stay_shown(self):
        self.publish("rig", rig())
        assemble_asset(self.project, "hero")
        self.publish("model", model(points=4))
        assemble_asset(self.project, "hero")
        self.client.post("/usd-assembly/demo/asset/hero/use-live")
        self.retire("damaged")
        self.assertEqual(self.lines()["geometry"], ("v002", "v002", "current"))
        self.assertEqual(self.read()["waiting"], [])

    def test_a_held_asset_stays_held(self):
        self.publish("rig", rig())
        assemble_asset(self.project, "hero")
        self.publish("model", model(points=4))
        assemble_asset(self.project, "hero")
        self.retire("damaged")
        self.assertEqual(self.lines()["geometry"], ("v001", "v002", "outdated"))
        self.assertEqual(asset_choices(self.project, "hero"), {"model": ["clean"]})

    def test_refused(self):
        self.retire("clean", status=400)
        self.retire("nothing", status=400)
        self.retire("damaged", retired=False, status=400)
        self.set_role(False)
        self.retire("damaged", status=403)


if __name__ == "__main__":
    unittest.main()

"""The routes of an animated element: the list the artist picks in, then its publish. The softwares are faked."""

from __future__ import annotations

import unittest

from routers import usd_assembly

from tests.dcc_router.test_usd_publish_routes import UsdPublishRouteCase
from tests.publisher.test_usd_shot_publish import animated_root
from tests.usd._shot_project import SHOT, ShotProjectTestCase

ANIM = {"filename": f"demo_sq{SHOT[0]}_sh{SHOT[1]}_anim_blocking_main", "department": "anim", "element": "hero01"}


class UsdShotPublishRouteTests(UsdPublishRouteCase, ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.client.app.include_router(usd_assembly.router, prefix="/usd-assembly")
        self.publish_asset("hero")
        self.set_planning(shot_assets=["char/hero"])
        self.exported = animated_root(5)

    def publish(self, *arguments, **fields):
        # The fixture of the shot publishes files, the one of the routes asks a software.
        case = UsdPublishRouteCase if arguments[0] in ("maya", "houdini") else ShotProjectTestCase
        return case.publish(self, *arguments, **fields)

    def test_elements_of_the_shot(self):
        answer = self.client.get(f"/usd-assembly/demo/shot/{SHOT[1]}/elements", params={"parent": SHOT[0]})
        hero = {"name": "hero01", "asset": "hero", "prim": "/assets/char/hero01", "decor": ""}
        self.assertEqual(answer.json(), [hero])
        missing = self.client.get("/usd-assembly/demo/shot/9990/elements", params={"parent": SHOT[0]})
        self.assertEqual(missing.status_code, 404)

    def test_both_softwares_publish_an_element_with_one_frame_on_each_side(self):
        for software in ("maya", "houdini"):
            with self.subTest(software):
                reply = self.publish(software, 200, **ANIM, nodes=["|hero"], frame_range=[1001, 1050])
                self.assertEqual((self.asked["department"], self.asked["frame_range"]), ("anim", [1000, 1051]))
                self.assertTrue(reply["dest_path"].endswith("_hero01.usd"), reply["dest_path"])
                self.assertTrue(reply["component"]["files"])

    def test_element_out_of_the_breakdown(self):
        detail = self.publish("maya", 400, **{**ANIM, "element": "hero02"})["detail"]
        self.assertIn("hero01", detail)


if __name__ == "__main__":
    unittest.main()

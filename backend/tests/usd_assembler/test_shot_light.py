"""The light rig of a shot, as the FLUX Shot node of Houdini exports it."""

from __future__ import annotations

import unittest

from dcc.houdini.hda.project_reader import assembled_files, shot_timing
from features.usd.reassembly import refresh_shot
from features.usd_assembler.shot_light import publish_shot_light

from tests.usd._shot_project import SHOT, ShotProjectTestCase, camera, layer

KEY = 'def Xform "lights" {\ndef DistantLight "key" {\nfloat inputs:intensity = 3\n}\n}'
EDIT = 'over "lights" {\nover "key" {\nfloat inputs:intensity = 9\n}\n}'


class ShotLightTests(ShotProjectTestCase):
    def setUp(self):
        super().setUp()
        self.set_planning()
        self.publish_shot(camera(35), "layout", "camera")
        refresh_shot(self.project, *SHOT)
        self.export = self.root / "light.usda"

    def publish_light(self, text):
        self.write(text, self.export)
        return publish_shot_light(self.export, self.project, *SHOT, user="lea")

    def test_the_rig_joins_the_shot_without_the_layers_of_the_scene(self):
        above = layer(KEY, "lights").replace("(\n", "(\nsubLayers = [@./shot_010_0020.usda@]\n", 1)
        published = self.publish_light(above)
        self.assertEqual((published["version"], published["stage"]), ("v001", "live"), published["warnings"])
        self.assertIn("1 sublayer(s) retire(s)", published["warnings"][0])
        self.assertNotIn("subLayers", published["root"].read_text(encoding="utf-8"))

        [shot] = assembled_files(self.project)
        self.assertEqual(shot["key"], "shot:%s/%s" % SHOT)
        self.assertEqual(shot_timing(shot["path"])[0], (1001, 1050))
        self.assertTrue(self.open(shot["path"]).GetPrimAtPath("/lights/key"))

    def test_a_rig_that_only_edits_older_lights_is_refused(self):
        for text in (layer(EDIT, "lights"), "#usda 1.0\n"):
            with self.assertRaises(ValueError):
                self.publish_light(text)
        with self.assertRaises(ValueError):
            publish_shot_light(self.root / "nope.usda", self.project, *SHOT)


if __name__ == "__main__":
    unittest.main()

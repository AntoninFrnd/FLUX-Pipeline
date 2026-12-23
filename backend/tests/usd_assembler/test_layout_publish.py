# USD_ASSEMBLER_V2 section 10 point 3: publish a decor layout from DCC placements
# (layout product of the set, ADR 0097 point 3).

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom

from features.usd_assembler import assembly_v2 as av
from features.usd_assembler import layout_publish as lpub
from features.usd_assembler.library import build_library

from .test_assembly_v2 import new_project

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
_ASM = "proj_set_town_assembly"
_LAYOUT = "proj_set_town_layout"


def _translate(x: float, y: float = 0.0, z: float = 0.0) -> list[float]:
    return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]


class LayoutPublish(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {"FLUX_PROXY_USD": "0"})
        env.start()
        self.addCleanup(env.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.project = new_project(Path(self._tmp.name))
        av.create_assembly(self.project, "town")
        av.edit_assembly(self.project, "town", [{"op": "add", "component": "utah", "count": 2}])   # v002
        self.asm_dir = av.assembly_dir(self.project, "town")
        self.layout_dir = av.layout_dir(self.project, "town")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _translation(self, stage: Usd.Stage, prim: str) -> Gf.Vec3d:
        return UsdGeom.Xformable(stage.GetPrimAtPath(prim)).GetLocalTransformation().ExtractTranslation()

    def test_publish_writes_layout_version_live_and_new_assembly_version(self) -> None:
        res = lpub.publish_layout(self.project, "town", {
            "|town|char|utah_01": _translate(5), "char/utah_02": _translate(0, 0, -3),
        }, user="adam", source="maya")
        self.assertEqual((res["layout_version"], res["version"]), ("v001", "v003"))
        self.assertEqual(self.layout_dir, self.project / "assets/set/town/usd/layout")
        self.assertEqual(res["layout"], self.layout_dir / "v001" / f"{_LAYOUT}_v001.usda")
        self.assertEqual(res["layout_live"], self.layout_dir / "live" / f"{_LAYOUT}_live.usda")
        self.assertEqual(res["warnings"], [])

        layer = Sdf.Layer.FindOrOpen(str(res["layout"]))
        spec = layer.GetPrimAtPath("/town/char/utah_01")
        self.assertEqual(spec.specifier, Sdf.SpecifierOver)
        self.assertEqual(sorted(spec.attributes.keys()), ["xformOp:transform", "xformOpOrder"])
        self.assertFalse(any(s.specifier == Sdf.SpecifierDef for s in [layer.GetPrimAtPath("/town"),
                                                                       layer.GetPrimAtPath("/town/char")]))

        stage = Usd.Stage.Open(str(self.asm_dir / "live" / f"{_ASM}_live.usda"))
        self.assertEqual(self._translation(stage, "/town/char/utah_01"), Gf.Vec3d(5, 0, 0))
        self.assertEqual(self._translation(stage, "/town/char/utah_02"), Gf.Vec3d(0, 0, -3))
        self.assertTrue(stage.GetPrimAtPath("/town/char/utah_01").IsInstance())

        town = next(a for a in build_library(self.project)["assemblies"] if a["name"] == "town")
        self.assertEqual((town["layout_version"], Path(town["layout"]).name), ("v001", f"{_LAYOUT}_live.usda"))

    def test_assembly_versions_freeze_their_layout(self) -> None:
        lpub.publish_layout(self.project, "town", {"utah_01": _translate(1), "utah_02": _translate(2)})   # v003
        lpub.publish_layout(self.project, "town", {"utah_01": _translate(7), "utah_02": _translate(2)})   # v004
        v3 = Usd.Stage.Open(str(self.asm_dir / "v003" / f"{_ASM}_v003.usda"))
        self.assertEqual(self._translation(v3, "/town/char/utah_01"), Gf.Vec3d(1, 0, 0))
        payload = Sdf.Layer.FindOrOpen(str(self.asm_dir / "v004" / f"{_ASM}_payload.usda"))
        self.assertEqual(list(payload.subLayerPaths),
                         [f"../../layout/v002/{_LAYOUT}_v002.usda", f"./{_ASM}_contents.usda"])
        # A later contents edit keeps the layout vNNN live/ points at, not the pointer.
        av.edit_assembly(self.project, "town", [{"op": "duplicate", "name": "utah_01"}])
        payload = Sdf.Layer.FindOrOpen(str(self.asm_dir / "v005" / f"{_ASM}_payload.usda"))
        self.assertEqual(list(payload.subLayerPaths)[0], f"../../layout/v002/{_LAYOUT}_v002.usda")
        stage = Usd.Stage.Open(str(self.asm_dir / "live" / f"{_ASM}_live.usda"))
        self.assertEqual(self._translation(stage, "/town/char/utah_01"), Gf.Vec3d(7, 0, 0))

    def test_unknown_missing_and_errors(self) -> None:
        res = lpub.publish_layout(self.project, "town", {"utah_01": _translate(1), "char/ghost_01": _ID})
        self.assertEqual(len(res["warnings"]), 2)
        self.assertIn("ghost_01", res["warnings"][0])
        self.assertIn("utah_02", res["warnings"][1])
        with self.assertRaises(ValueError):
            lpub.publish_layout(self.project, "town", {"ghost_01": _ID})
        with self.assertRaises(ValueError):
            lpub.publish_layout(self.project, "town", {"utah_01": [1, 2, 3]})
        with self.assertRaises(ValueError):
            lpub.publish_layout(self.project, "nope", {"utah_01": _ID})
        # The failed matrix did not leave a reserved layout version behind.
        self.assertEqual(sorted(p.name for p in self.layout_dir.iterdir()), ["live", "v001"])


if __name__ == "__main__":
    unittest.main()

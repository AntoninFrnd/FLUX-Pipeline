# test_publish.py — light-export publish: immutable vNNN/ folder + live/ pointer layer
# (ADR 0017) in the publish's {variant} folder (ADR 0097).

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pxr import Usd

from core import tokens_store as tok
from core.publish_store import usd_pointer
from features.usd_export import AnimData, LightAsset, MeshData, SkeletonData, publish_light_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_ID = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)


def _asset() -> LightAsset:
    return LightAsset(
        asset="tmp",
        skeleton=SkeletonData(joints=["Root"], bind_transforms=[_ID], rest_transforms=[_ID]),
        meshes=[MeshData(
            name="body",
            points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
            face_vertex_counts=[3],
            face_vertex_indices=[0, 1, 2],
        )],
    )


class PublishLightAsset(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["david"] = "char"
        tok.save_tokens(self.project, tokens)

    def _dest(self, step: str, task: str) -> tuple[Path, str]:
        toks = {"project": "proj", "type": "char", "name": "david", "step": step, "task": task,
                "variant": "main"}
        return layout.variant_dir(self.project, toks), f"proj_char_david_{step}_{task}_main"

    def test_first_publish_creates_version_folder_and_live_layer(self):
        dest, base = self._dest("geo", "modeling")
        res = publish_light_asset(_asset(), self.project, fmt="usd", dest_dir=dest, base_name=base, user="adam")
        folder = dest / "v001"
        self.assertEqual((res["version"], res["folder"]), ("v001", folder))
        self.assertTrue((folder / f"{base}.usd").exists())
        self.assertTrue((folder / f"{base}_model.usd").exists())
        # ADR 0034: a geo publish is geometry only, the skeleton is the rig's.
        self.assertFalse((folder / f"{base}_skel.usd").exists())
        live = dest / "live" / f"{base}_live.usd"
        self.assertEqual(res["root"], live)
        flux = usd_pointer.read_layer_flux(live)
        self.assertEqual((flux["version"], flux["target"]), ("v001", f"../v001/{base}.usd"))

        stage = Usd.Stage.Open(str(live))
        # live/ repeats the root defaultPrim (name token, ADR 0019) and composes the version
        self.assertEqual(stage.GetDefaultPrim().GetName(), "david")
        self.assertTrue(stage.GetPrimAtPath("/david/geo/render/body").IsValid())
        self.assertFalse(stage.GetPrimAtPath("/david/skel/Skeleton").IsValid())
        self.assertEqual(stage.GetPrimAtPath("/david").GetTypeName(), "Xform")
        self.assertTrue(any("squelette" in w for w in res["warnings"]))
        del stage  # Windows: a crate .usd stays memory-mapped while its stage lives, blocking cleanup

    def test_second_publish_keeps_versions_and_moves_live(self):
        dest, base = self._dest("geo", "modeling")
        publish_light_asset(_asset(), self.project, fmt="usd", dest_dir=dest, base_name=base)
        res2 = publish_light_asset(_asset(), self.project, fmt="usd", dest_dir=dest, base_name=base)
        self.assertEqual(res2["version"], "v002")
        self.assertTrue((dest / "v001" / f"{base}.usd").exists())
        self.assertEqual(usd_pointer.read_layer_flux(dest / "live" / f"{base}_live.usd")["version"], "v002")
        stage = Usd.Stage.Open(str(dest / "v001" / f"{base}.usd"))
        self.assertTrue(stage.GetPrimAtPath("/david/geo/render/body").IsValid())
        del stage  # release the memory-mapped crate before cleanup (Windows)

    def test_department_keeps_only_its_data(self):
        anim = AnimData(joints=["Root"], times=[1.0, 2.0], translations=[[(0, 0, 0)], [(1, 0, 0)]],
                        rotations=[[(0, 0, 0, 1)], [(0, 0, 0, 1)]], scales=[[(1, 1, 1)], [(1, 1, 1)]])
        full = LightAsset(**{**_asset().__dict__, "anim": anim})
        dest, base = self._dest("geo", "modeling")
        geo = publish_light_asset(full, self.project, fmt="usda", dest_dir=dest, base_name=base)
        self.assertNotIn("anim", geo["layers"])
        self.assertIn("anim", geo["warnings"][0])
        dest, base = self._dest("rig", "rigging")
        rig = publish_light_asset(full, self.project, fmt="usda", dest_dir=dest, base_name=base)
        stage = Usd.Stage.Open(str(rig["version_root"]))
        self.assertTrue(stage.GetPrimAtPath("/david/skel/Skeleton").IsValid())
        self.assertFalse(stage.GetPrimAtPath("/david/geo/render/body").IsValid())
        self.assertEqual(len(rig["warnings"]), 2)
        dest, base = self._dest("anim", "animation")
        clip = publish_light_asset(full, self.project, fmt="usda", dest_dir=dest, base_name=base)
        self.assertIn("anim", clip["layers"])
        dest, base = self._dest("fx", "fx")
        with self.assertRaisesRegex(ValueError, "non publiable"):
            publish_light_asset(full, self.project, fmt="usda", dest_dir=dest, base_name=base)
        self.assertFalse(dest.exists() and any(dest.iterdir()))

    def test_new_geo_while_a_rig_is_published_asks_for_a_rig_republish(self):
        dest, base = self._dest("rig", "rigging")
        publish_light_asset(_asset(), self.project, fmt="usda", dest_dir=dest, base_name=base)
        dest, base = self._dest("geo", "modeling")
        res = publish_light_asset(_asset(), self.project, fmt="usda", dest_dir=dest, base_name=base)
        self.assertTrue(any("proj_char_david_rig_rigging_main est deja publie" in w for w in res["warnings"]),
                        res["warnings"])

    def test_name_outside_the_convention_is_refused(self):
        with self.assertRaisesRegex(ValueError, "nom de publish invalide"):
            publish_light_asset(_asset(), self.project, dest_dir=self.project / "x", base_name="DAVID")


if __name__ == "__main__":
    unittest.main()

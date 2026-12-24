"""The asset assembled in a project: it follows the live versions, and holds the last ones that went together."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from features.usd import _assembling, asset_component
from features.usd.asset_component import ComponentState, assemble_asset, component_state
from flux_usd import UsdFileError
from pxr import Sdf, Usd, UsdGeom, UsdShade, UsdSkel

from tests.usd._project import UsdProjectTestCase, look, model, rig

STEM = "asset_hero"


class AssetTestCase(UsdProjectTestCase):
    def setUp(self):
        super().setUp()
        self.folder = self.project / "assets" / "char" / "hero" / "usd"

    def assemble(self):
        report = assemble_asset(self.project, "hero")
        # These files are stored without the publish that records what they were made on.
        findings = [finding for finding in report.findings if finding.code != "notCompared"]
        return report.files, [(finding.level.value, finding.code) for finding in findings]

    def folders_read(self):
        """`live` or `vNNN` for each department file, the strongest first."""
        payload = Sdf.Layer.OpenAsAnonymous(str(self.folder / "payload.usda"))
        folders: list[str] = []
        for name in payload.subLayerPaths:
            department = Sdf.Layer.OpenAsAnonymous(str(self.folder / name))
            published = department.subLayerPaths[0]
            self.assertTrue(published.startswith("../"), published)
            folders.append(published.split("/")[-2])
        return folders

    def body(self):
        stage = Usd.Stage.Open(str(self.folder / f"{STEM}.usda"))
        for layer in stage.GetUsedLayers():
            layer.Reload(force=True)
        self.addCleanup(lambda: stage)
        return stage.GetPrimAtPath("/hero/body")

    def point_count(self):
        return len(UsdGeom.Mesh(self.body()).GetPointsAttr().Get())

    def publish_hero(self):
        self.publish("model", model())
        self.publish("rig", rig())
        self.publish("look", look())


class FollowingLiveTests(AssetTestCase):
    def test_every_department_is_in_the_asset(self):
        self.publish_hero()
        files = [str(self.folder / f"{name}.usda") for name in (STEM, "payload", "mtl", "rig", "geo")]
        self.assertEqual(self.assemble(), (files, []))
        self.assertEqual(sorted(map(str, self.folder.iterdir())), sorted(files))
        self.assertEqual(self.folders_read(), ["live", "live", "live"])

        body = self.body()
        self.assertEqual(self.point_count(), 3)
        self.assertEqual(len(UsdSkel.BindingAPI(body).GetJointWeightsAttr().Get()), 3)
        material = UsdShade.MaterialBindingAPI(body).ComputeBoundMaterial()[0]
        self.assertEqual(material.GetPath(), Sdf.Path("/hero/mtl/skin"))

    def test_state_names_the_versions_that_go_together(self):
        self.publish_hero()
        self.publish("look", look())
        self.assemble()
        state = component_state(self.project, "hero")
        self.assertEqual(state, ComponentState({"geometry": "v001", "rig": "v001", "look": "v002"}))

    def test_department_that_has_not_published_is_left_out(self):
        self.publish("model", model())
        files, findings = self.assemble()
        self.assertEqual((len(files) > 0, findings), (True, []))
        self.assertEqual(self.folders_read(), ["live"])

    def test_rig_without_a_model_assembles_nothing(self):
        self.publish("rig", rig())
        self.assertEqual(self.assemble(), ([], [("warning", "noGeometry")]))
        self.assertFalse(self.folder.exists())
        self.assertIsNone(component_state(self.project, "hero"))

    def test_unknown_asset_is_refused(self):
        with self.assertRaises(ValueError):
            assemble_asset(self.project, "nobody")

    def test_publish_during_the_build_is_not_missed(self):
        self.publish("model", model())
        build = asset_component.build_component
        late_exports = [rig()]

        def build_while_the_rig_publishes(plan, folder):
            report = build(plan, folder)
            if late_exports:
                self.publish("rig", late_exports.pop())
            return report

        with mock.patch.object(asset_component, "build_component", build_while_the_rig_publishes):
            self.assemble()
        self.assertEqual(self.folders_read(), ["live", "live"])


class HeldTests(AssetTestCase):
    def test_model_that_breaks_the_rig_waits_for_it(self):
        self.publish_hero()
        self.assemble()
        self.publish("model", model(points=4))

        files, findings = self.assemble()
        self.assertTrue(files)
        self.assertIn(("blocking", "skinPoints"), findings)
        self.assertEqual(self.folders_read(), ["v001", "v001", "v001"])
        self.assertEqual(self.point_count(), 3)

    def test_component_says_what_it_holds_and_why(self):
        self.publish_hero()
        self.assemble()
        self.publish("model", model(points=4))
        self.assemble()

        state = component_state(self.project, "hero")
        self.assertEqual(state.versions, {"geometry": "v001", "rig": "v001", "look": "v001"})
        self.assertEqual(len(state.waiting), 1)
        self.assertTrue(state.waiting[0].startswith("skinPoints: "), state.waiting)

    def test_another_publish_does_not_release_it(self):
        self.publish_hero()
        self.assemble()
        self.publish("model", model(points=4))
        self.assemble()
        self.publish("look", look())
        self.assemble()
        self.assertEqual(self.folders_read(), ["v001", "v001", "v001"])

    def test_it_follows_live_again_once_the_rig_is_redone(self):
        self.publish_hero()
        self.assemble()
        self.publish("model", model(points=4))
        self.assemble()
        self.publish("rig", rig(points=4))

        files, findings = self.assemble()
        self.assertEqual((len(files) > 0, findings), (True, []))
        self.assertEqual(self.folders_read(), ["live", "live", "live"])
        self.assertEqual(self.point_count(), 4)
        state = component_state(self.project, "hero")
        self.assertEqual(state, ComponentState({"geometry": "v002", "rig": "v002", "look": "v001"}))

    def test_nothing_is_written_when_nothing_went_together_yet(self):
        self.publish("model", model(points=4))
        self.publish("rig", rig())
        self.assertEqual(self.assemble(), ([], [("blocking", "skinPoints")]))
        self.assertFalse(self.folder.exists())

    def test_rig_in_the_unit_of_maya_waits_beside_a_model_in_metres(self):
        self.publish("model", model())
        self.assemble()
        self.publish("rig", rig(unit=0.01))
        self.assertIn(("blocking", "units"), self.assemble()[1])
        self.assertEqual(self.folders_read(), ["v001"])


class WritingTests(AssetTestCase):
    def test_refused_file_keeps_the_component_and_leaves_no_temporary_folder(self):
        self.publish_hero()
        self.assemble()
        before = (self.folder / f"{STEM}.usda").read_bytes()
        with (
            mock.patch.object(_assembling.os, "replace", side_effect=OSError("refused")),
            self.assertRaises(UsdFileError),
        ):
            assemble_asset(self.project, "hero")
        self.assertEqual((self.folder / f"{STEM}.usda").read_bytes(), before)
        self.assertEqual(sorted(os.listdir(self.folder.parent)), ["geo", "rig", "shading", "usd"])


if __name__ == "__main__":
    unittest.main()

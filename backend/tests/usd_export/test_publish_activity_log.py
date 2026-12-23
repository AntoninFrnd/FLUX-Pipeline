"""A USD publish leaves the same traces as any other publish: a note in modif_logs.json and an activity event."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Usd, UsdGeom, UsdShade

from core import tokens_store
from features.usd_export import LightAsset, MeshData, SkeletonData, publish_light_asset
from features.usd_export.look_export import publish_look_asset
from flux_naming import layout
from flux_naming import tokens as naming_tokens

GEO = "proj_char_david_geo_modeling_main"
LOOK = "proj_char_david_shading_lookdev_main"


class UsdPublishLog(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name) / "proj"
        self.project.mkdir()
        tokens = naming_tokens.build_default_tokens()
        tokens["name"]["david"] = "char"
        tokens_store.save_tokens(self.project, tokens)

        activity = mock.patch("features.activity.api.log_publish")
        self.log_publish = activity.start()
        self.addCleanup(activity.stop)

    def test_light_publish_keeps_author_note_version_and_file(self) -> None:
        dest = self._publish_light(user="adam", description="new hands")

        self._assert_first_note(dest, GEO, "adam", "new hands")
        self.log_publish.assert_called_once_with("adam", f"{GEO}_v001.usda", "proj", dest_folder=dest)

    def test_look_publish_keeps_author_note_version_and_file(self) -> None:
        dest = self._variant_folder("shading", "lookdev")
        publish_look_asset(
            self._look_source(),
            self.project,
            fmt="usda",
            dest_dir=dest,
            base_name=LOOK,
            user="adam",
            description="wet skin",
        )

        self._assert_first_note(dest, LOOK, "adam", "wet skin")
        self.log_publish.assert_called_once_with("adam", f"{LOOK}_v001.usda", "proj", dest_folder=dest)

    def test_a_failing_log_never_fails_the_publish(self) -> None:
        self.log_publish.side_effect = OSError("disk")

        dest = self._publish_light(user="", description="")

        self.assertTrue((dest / "v001" / f"{GEO}.usda").is_file())

    def _publish_light(self, user: str, description: str) -> Path:
        dest = self._variant_folder("geo", "modeling")
        triangle = MeshData(
            name="body",
            points=[(0, 0, 0), (1, 0, 0), (1, 1, 0)],
            face_vertex_counts=[3],
            face_vertex_indices=[0, 1, 2],
        )
        publish_light_asset(
            LightAsset(asset="tmp", skeleton=SkeletonData(joints=[], bind_transforms=[], rest_transforms=[]), meshes=[triangle]),
            self.project,
            fmt="usda",
            dest_dir=dest,
            base_name=GEO,
            user=user,
            description=description,
        )
        return dest

    def _look_source(self) -> Path:
        source = self.project.parent / "look_export.usda"
        stage = Usd.Stage.CreateNew(str(source))
        body = UsdGeom.Mesh.Define(stage, "/david/body").GetPrim()
        skin = UsdShade.Material.Define(stage, "/david/mtl/skin")
        UsdShade.MaterialBindingAPI.Apply(body).Bind(skin)
        stage.SetDefaultPrim(stage.GetPrimAtPath("/david"))
        stage.Save()
        return source

    def _variant_folder(self, step: str, task: str) -> Path:
        tokens = {"project": "proj", "type": "char", "name": "david", "step": step, "task": task, "variant": "main"}
        return layout.variant_dir(self.project, tokens)

    def _assert_first_note(self, dest: Path, base: str, user: str, description: str) -> None:
        """The artist's note comes before the ones the USD check may add."""
        note = json.loads((dest / "modif_logs.json").read_text(encoding="utf-8"))[0]
        found = (note["name"], note["version"], note["modification"], note["user"])
        self.assertEqual(found, (base, "v001", description, user))


if __name__ == "__main__":
    unittest.main()

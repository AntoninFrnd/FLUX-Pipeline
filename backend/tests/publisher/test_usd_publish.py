"""A department published as USD: checked before it is stored, then the asset is assembled again."""

from __future__ import annotations

import ctypes
import shutil
import sys
import unittest
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest import mock

import providers  # noqa: F401  (flux_contracts on sys.path)
from features.publisher.api import (
    SceneExport,
    UsdPublishRefusedError,
    UsdPublishRequest,
    copy_publish,
    publish_usd_department,
)
from flux_contracts import EntityRef, Traits
from flux_naming.naming import build_filename, get_base_name
from flux_naming.tokens import default_task
from providers import live_versions
from pxr import Sdf, Usd, UsdGeom, UsdShade, UsdSkel

from tests.usd._project import STEPS, UsdProjectTestCase, look, model, rig


class UsdPublishTestCase(UsdProjectTestCase):
    def setUp(self):
        super().setUp()
        journal = mock.patch("features.publisher.api.log_publish")
        self.journal = journal.start()
        self.addCleanup(journal.stop)

    def request(self, department, **fields):
        step = STEPS[department]
        slots = {"project": "demo", "type": "char", "name": "hero", "step": step, "variant": "main"}
        slots["task"] = default_task(self.tokens, step)
        values = {"filename": get_base_name(build_filename(slots)), "department": department, "user": "tester"}
        return UsdPublishRequest(self.project, "demo", **{**values, **fields})

    def publish_text(self, department, text, loaded=(), **fields):
        """Publish *text* as the software would have exported it, with the files *loaded* in its scene."""

        def export(file):
            file.write_text(text, encoding="utf-8")
            return SceneExport([], [str(path) for path in loaded])

        return publish_usd_department(self.request(department, **fields), export)

    def component(self):
        folder = self.project / "assets" / "char" / "hero" / "usd"
        return folder / "asset_hero.usda"

    def points(self):
        stage = Usd.Stage.Open(str(self.component()))
        for layer in stage.GetUsedLayers():
            layer.Reload(force=True)
        return len(UsdGeom.Mesh(stage.GetPrimAtPath("/hero/body")).GetPointsAttr().Get())


def textured_look(texture, color_space=""):
    inputs = f"asset inputs:file = @{texture}@\n{color_space}\ntoken outputs:surface\n"
    return look().replace("token outputs:surface\n}", inputs + "}", 1)


@contextmanager
def held_open(file):
    """*file* as a software that shares nothing holds it: nobody else can read it."""
    kernel = ctypes.windll.kernel32
    kernel.CreateFileW.restype = ctypes.c_void_p
    read_only, no_share, must_exist = 0x80000000, 0, 3
    handle = ctypes.c_void_p(kernel.CreateFileW(str(file), read_only, no_share, None, must_exist, 0, None))
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


class PublishedDepartmentTests(UsdPublishTestCase):
    def publish_hero(self):
        body = self.publish_text("model", model())
        # A stage on live reads the pointer, then the version behind it.
        pointer = next((body.file.parent.parent / "live").glob("*.usd"))
        skin = self.publish_text("rig", rig(), loaded=[pointer, body.file])
        return body, skin, self.publish_text("look", look(), loaded=[body.file, skin.file])

    def test_model_rig_and_look_are_in_the_asset(self):
        *_, last = self.publish_hero()
        self.assertEqual((last.version, last.problem, last.findings), ("v001", "", []))
        self.assertEqual(last.asset.files[0], str(self.component()))
        self.assertEqual((last.asset.waiting, last.asset.findings), ([], []))

        stage = Usd.Stage.Open(str(self.component()))
        body = stage.GetPrimAtPath("/hero/body")
        self.assertEqual(len(UsdSkel.BindingAPI(body).GetJointWeightsAttr().Get()), 3)
        material = UsdShade.MaterialBindingAPI(body).ComputeBoundMaterial()[0]
        self.assertEqual(material.GetPath(), Sdf.Path("/hero/mtl/skin"))

    def test_new_model_that_breaks_the_rig_leaves_the_asset_as_it_was(self):
        self.publish_hero()
        result = self.publish_text("model", model(points=4))
        self.assertEqual((result.version, result.problem), ("v002", ""))
        self.assertTrue(any(reason.startswith("topology") for reason in result.asset.waiting), result.asset.waiting)
        self.assertEqual(self.points(), 3)

    def test_asset_follows_the_lock_of_a_department(self):
        self.publish_text("model", model())
        self.publish_text("model", model(points=4))
        self.assertEqual(self.points(), 4)

        task = (EntityRef("demo", "entity:asset", "hero"), Traits({"step": "geo"}))
        with (
            mock.patch("core.paths.get_projects_dir", return_value=self.root),
            mock.patch("providers.live_versions.roles.may_act", return_value=True),
            mock.patch("providers.live_versions.roles.is_lead", return_value=True),
        ):
            locked = live_versions.lock(*task, "v001", "the client chose it")
            self.assertEqual(self.points(), 3)
            self.assertEqual(locked.warnings, [])
            live_versions.unlock(*task)
            self.assertEqual(self.points(), 4)

    def test_lock_says_that_the_asset_did_not_follow(self):
        self.publish_text("model", model())
        self.publish_text("model", model(points=4))
        self.publish_text("rig", rig(points=4))

        task = (EntityRef("demo", "entity:asset", "hero"), Traits({"step": "geo"}))
        with (
            mock.patch("core.paths.get_projects_dir", return_value=self.root),
            mock.patch("providers.live_versions.roles.may_act", return_value=True),
            mock.patch("providers.live_versions.roles.is_lead", return_value=True),
        ):
            waits = live_versions.lock(*task, "v001", "the client chose it")
            self.assertEqual(waits.version, "v001")
            self.assertTrue(any("skinPoints" in warning for warning in waits.warnings), waits.warnings)
            with mock.patch("features.usd.reassembly.assemble_asset", side_effect=PermissionError("held")):
                failed = live_versions.unlock(*task)
            self.assertEqual(failed.version, "v002")
            self.assertTrue(any("held" in warning for warning in failed.warnings), failed.warnings)

    @unittest.skipUnless(sys.platform == "win32", "only Windows refuses to read a file held open")
    def test_publish_stands_when_its_live_file_is_held(self):
        first = self.publish_text("model", model())
        with held_open(next((first.file.parent.parent / "live").glob("*.usd"))):
            result = self.publish_text("model", model(points=4))
        self.assertEqual(result.version, "v002")
        self.assertIn("v002", result.problem)
        self.assertIsNone(result.asset)
        self.assertRegex(result.warnings[-1], "assemblé : .+")

    def test_first_department_says_what_the_asset_waits_for(self):
        result = self.publish_text("look", look())
        self.assertEqual(result.asset.files, [])
        self.assertEqual([finding.code for finding in result.asset.findings], ["noGeometry"])

    def test_failed_proxy_is_told_and_the_asset_assembled(self):
        with (
            mock.patch("flux_actions.switch.proxy_usd_enabled", return_value=True),
            mock.patch("flux_actions.commands.generate_proxy.generate_proxy", side_effect=RuntimeError("decimation crashed")),
        ):
            result = self.publish_text("model", model())
        self.assertTrue(any("decimation crashed" in warning for warning in result.warnings), result.warnings)
        self.assertEqual(result.asset.files[0], str(self.component()))

    def test_another_variant_does_not_enter_the_asset(self):
        used = self.publish_text("model", model())
        other = self.request("model").filename.replace("_main", "_alt")
        result = self.publish_text("model", model(points=4), filename=other)
        self.assertEqual((result.version, result.asset), ("v001", None))
        self.assertTrue(result.file.is_file())
        self.assertIn(used.file.stem.removesuffix("_v001"), result.warnings[-1])
        self.assertEqual(self.points(), 3)

    def test_nothing_is_left_beside_the_version(self):
        result = self.publish_text("model", model())
        names = sorted(path.name for path in result.file.parent.parent.iterdir())
        self.assertEqual(names, ["live", "modif_logs.json", "v001"])
        self.journal.assert_called_once()

    def test_department_made_on_unknown_files_does_not_invent_them(self):
        self.publish_text("model", model())
        result = self.publish_text("rig", rig(), loaded=[self.root / "elsewhere" / "v001" / "body.usd"])
        self.assertEqual([finding.code for finding in result.asset.findings], ["notCompared"])

    def test_two_loaded_versions_of_a_model_tell_nothing(self):
        first = self.publish_text("model", model())
        second = self.publish_text("model", model())
        result = self.publish_text("rig", rig(), loaded=[first.file, second.file])
        self.assertEqual([finding.code for finding in result.asset.findings], ["notCompared"])

    def test_texture_path_starts_from_the_version(self):
        texture = self.project / "assets" / "char" / "hero" / "skin.png"
        texture.parent.mkdir(parents=True, exist_ok=True)
        texture.write_bytes(b"png")
        text = textured_look(texture.as_posix(), 'token inputs:sourceColorSpace = "sRGB"')
        result = self.publish_text("look", text)
        layer = Sdf.Layer.OpenAsAnonymous(str(result.file))
        written = layer.GetAttributeAtPath("/hero/mtl/skin/preview.inputs:file").default.path
        self.assertFalse(Path(written).is_absolute())
        self.assertEqual((result.file.parent / written).resolve(), texture)

    def test_texture_outside_the_project_travels_with_the_publish(self):
        texture = self.root / "desktop" / "skin.png"
        texture.parent.mkdir()
        texture.write_bytes(b"png")
        text = textured_look(texture.as_posix(), 'token inputs:sourceColorSpace = "sRGB"')
        first, second = self.publish_text("look", text), self.publish_text("look", text)

        for result in (first, second):
            layer = Sdf.Layer.OpenAsAnonymous(str(result.file))
            written = layer.GetAttributeAtPath("/hero/mtl/skin/preview.inputs:file").default.path
            self.assertRegex(written, r"^\.\./files/\w{16}/skin\.png$")
            self.assertEqual((result.file.parent / written).read_bytes(), b"png")
        self.assertEqual(len(list((first.file.parent.parent / "files").iterdir())), 1)

    def test_plain_usd_travels_with_the_layers_it_reads_outside(self):
        desktop = self.root / "desktop"
        desktop.mkdir()
        (desktop / "wood.png").write_bytes(b"png")
        floor = '#usda 1.0\ndef Scope "floor" {\nasset wood = @./wood.png@\n}\n'
        (desktop / "floor.usda").write_text(floor, encoding="utf-8")
        source = desktop / "layout.usda"
        source.write_text("#usda 1.0\n(\nsubLayers = [@./floor.usda@]\n)\n", encoding="utf-8")

        folder = self.project / "assets" / "char" / "hero" / "geo" / "modeling" / "main"
        copy_publish(source, folder, self.request("model").filename, "", "tester", "demo")
        shutil.rmtree(desktop)

        stage = Usd.Stage.Open(str(next(folder.glob("v001/*.usda"))))
        wood = stage.GetAttributeAtPath("/floor.wood").Get().resolvedPath
        self.assertEqual(Path(wood).read_bytes(), b"png")


class RefusedPublishTests(UsdPublishTestCase):
    def test_warning_asks_for_a_reason_then_keeps_it_in_the_note(self):
        with self.assertRaises(UsdPublishRefusedError) as refused:
            self.publish_text("model", model(unit=0.01))
        self.assertTrue(refused.exception.needs_reason)
        self.assertEqual([finding.code for finding in refused.exception.findings], ["metersPerUnit"])
        self.assertEqual(list(self.project.rglob("*.usd")), [])

        result = self.publish_text("model", model(unit=0.01), description="first", override_reason="old scene")
        note = (result.file.parent.parent / "modif_logs.json").read_text(encoding="utf-8")
        self.assertIn("first (metersPerUnit accepté : old scene)", note)

    def test_blocking_problem_never_passes(self):
        with self.assertRaises(UsdPublishRefusedError) as refused:
            self.publish_text("look", textured_look("skin.png"), override_reason="please")
        self.assertFalse(refused.exception.needs_reason)

    def test_name_must_be_the_one_of_the_department(self):
        cases = {
            "wrong step": replace(self.request("rig"), department="model"),
            "unknown asset": self.request("model", filename="demo_char_nobody_geo_modeling_main"),
            "no name": self.request("model", filename="hero"),
        }
        for case, request in cases.items():
            with self.subTest(case), self.assertRaises(ValueError):
                publish_usd_department(request, mock.Mock(side_effect=AssertionError("exported")))


if __name__ == "__main__":
    unittest.main()

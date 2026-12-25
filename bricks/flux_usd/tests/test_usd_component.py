"""A hero assembled from its published files: the right winner on each opinion, nothing written when it must wait."""

from __future__ import annotations

import os
import unittest
from dataclasses import replace
from unittest import mock

from flux_usd import DEPARTMENTS, ComponentPlan, Level, UsdFileError, build_component, clean_file
from flux_usd.core.component_plan import read_component_plan
from pxr import Sdf, Usd, UsdGeom, UsdShade, UsdSkel
from usd_scenes import HEADER, UsdSceneTestCase

# Number of points of the body in each model and LOD: enough to know which one is shown.
BODY_POINTS = {"clean": {"high": 6, "low": 4}, "damaged": {"high": 5, "low": 3}}


def in_variants(body, points=BODY_POINTS):
    """The set `lod` in each variant of the set `model`; *body* gives the content for a number of points."""
    models = []
    for model, lods in points.items():
        inner = "\n".join(f'"{lod}" {{\n{body(count)}\n}}' for lod, count in lods.items())
        models.append(
            f'"{model}" (\nvariants = {{\nstring lod = "high"\n}}\nprepend variantSets = "lod"\n) {{\n'
            f'variantSet "lod" = {{\n{inner}\n}}\n}}'
        )
    return 'variantSet "model" = {\n' + "\n".join(models) + "\n}"


def root(content, kind="Xform", sets="", choices=""):
    variants = f"prepend variantSets = [{sets}]\nvariants = {{\n{choices}\n}}\n" if sets else ""
    return HEADER.format(root="hero") + f'def {kind} "hero" (\n{variants}) {{\n{content}\n}}\n'


def mesh(name, count):
    points = ", ".join(f"({index}, {index % 2}, 0)" for index in range(count))
    return (
        f'def Mesh "{name}" {{\nint[] faceVertexCounts = [{count}]\n'
        f"int[] faceVertexIndices = {list(range(count))}\npoint3f[] points = [{points}]\n}}"
    )


def skinned(name, count):
    return (
        f'def Mesh "{name}" (\nprepend apiSchemas = ["SkelBindingAPI"]\n) {{\nrel skel:skeleton = </hero/skel>\n'
        f'int[] primvars:skel:jointIndices = {[0] * count} (\ninterpolation = "vertex"\nelementSize = 1\n)\n'
        f'float[] primvars:skel:jointWeights = {[1] * count} (\ninterpolation = "vertex"\nelementSize = 1\n)\n}}'
    )


def group(content):
    return f'def Xform "geo" {{\n{content}\n}}'


def model_export(points=BODY_POINTS, parts=("eyes",)):
    variants = in_variants(lambda count: group(mesh("body", count)), points)
    fixed = group("\n".join(mesh(part, 3) for part in parts))
    return root(f"{fixed}\n{variants}", sets='"model"', choices='string model = "clean"')


def rig_export(points=BODY_POINTS):
    skeleton = (
        'def Skeleton "skel" {\nuniform token[] joints = ["root"]\n'
        "uniform matrix4d[] bindTransforms = [((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))]\n"
        "uniform matrix4d[] restTransforms = [((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))]\n}"
    )
    variants = in_variants(lambda count: group(skinned("body", count)), points)
    content = f"{skeleton}\n{group(skinned('eyes', 3))}\n{variants}"
    return root(content, "SkelRoot", sets='"model"', choices='string model = "clean"')


def look_export(color="red", part="body"):
    materials = "\n".join(
        f'def Material "{name}" {{\ntoken outputs:surface.connect = </hero/mtl/{name}/preview.outputs:surface>\n'
        f'def Shader "preview" {{\nuniform token info:id = "UsdPreviewSurface"\ntoken outputs:surface\n}}\n}}'
        for name in ("red", "blue")
    )
    bindings = "\n".join(
        f'"{name}" {{\n'
        + group(
            f'def Mesh "{part}" (\nprepend apiSchemas = ["MaterialBindingAPI"]\n) {{\n'
            f"rel material:binding = </hero/mtl/{name}>\n}}"
        )
        + "\n}"
        for name in ("red", "blue")
    )
    content = f'def Scope "mtl" {{\n{materials}\n}}\nvariantSet "color" = {{\n{bindings}\n}}'
    return root(content, sets='"color"', choices=f'string color = "{color}"')


GROOM = root('def BasisCurves "hair" {\nint[] curveVertexCounts = [2]\npoint3f[] points = [(0, 0, 0), (0, 1, 0)]\n}')


class ComponentTestCase(UsdSceneTestCase):
    def setUp(self):
        super().setUp()
        self.component = self.folder / "asset" / "usd"

    def publish(self, department, export, version=1, line="main"):
        """Clean *export* into a version, and put the `live` pointer of the line on it."""
        task = self.folder / "asset" / department / line
        result = task / f"v{version:03}" / "hero.usda"
        result.parent.mkdir(parents=True)
        clean_file(self.write(export), result, DEPARTMENTS[department], "hero", 25)

        pointer = Sdf.Layer.CreateAnonymous(".usda")
        pointer.subLayerPaths = [f"../v{version:03}/hero.usda"]
        pointer.defaultPrim = "hero"
        for key, value in {"metersPerUnit": 1.0, "upAxis": "Y", "timeCodesPerSecond": 25.0}.items():
            pointer.pseudoRoot.SetInfo(key, value)
        live = task / "live" / "hero_live.usda"
        live.parent.mkdir(exist_ok=True)
        # Written like the pointer of the pipeline, without the layer cache of USD.
        live.write_text(pointer.ExportToString(), encoding="utf-8")
        # USD on Windows compares the times of a file to the second: two versions of a test would look the same.
        os.utime(live, (version, version))
        return live

    def version(self, department, number=1):
        return self.folder / "asset" / department / "main" / f"v{number:03}" / "hero.usda"

    def publish_hero(self):
        """Every department published once, the rig and the look made on the first model."""
        made_on = {"geometry": self.version("model")}
        return ComponentPlan(
            "hero",
            "hero_component",
            geometry=self.publish("model", model_export()),
            rig=self.publish("rig", rig_export()),
            look=self.publish("look", look_export()),
            made_on={"rig": made_on, "look": made_on},
        )

    def build(self, plan):
        report = build_component(plan, self.component)
        return report, [(finding.level.value, finding.code) for finding in report.findings]

    def open(self, folder=None, load=Usd.Stage.LoadAll):
        """The component as a shot reads it: one copy of the asset, referenced."""
        folder = folder or self.component
        component = (folder / "hero_component.usda").as_posix()
        text = f'#usda 1.0\ndef "hero01" (\nprepend references = @{component}@\n) {{\n}}\n'
        shot = Usd.Stage.Open(str(self.write(text, f"shot_{folder.name}.usda")), load)
        # An older pointer may still be in the layer cache of USD.
        shot.Reload()
        # A prim does not keep its stage alive.
        self.addCleanup(lambda: shot)
        return shot.GetPrimAtPath("/hero01")


def body_points(asset):
    return len(
        UsdGeom.Mesh(asset.GetStage().GetPrimAtPath(asset.GetPath().AppendPath("geo/body"))).GetPointsAttr().Get()
    )


def material(asset):
    body = asset.GetStage().GetPrimAtPath(asset.GetPath().AppendPath("geo/body"))
    return UsdShade.MaterialBindingAPI(body).ComputeBoundMaterial()[0].GetPrim().GetName()


def select(asset, **choices):
    for set_name, variant in choices.items():
        asset.GetVariantSet(set_name).SetVariantSelection(variant)


class CompositionTests(ComponentTestCase):
    def test_every_department_brings_its_part(self):
        report, findings = self.build(self.publish_hero())
        self.assertEqual(findings, [])
        self.assertEqual(
            report.files,
            [
                str(self.component / name)
                for name in ("hero_component.usda", "payload.usda", "mtl.usda", "rig.usda", "geo.usda")
            ],
        )
        self.assertEqual(sorted(map(str, self.component.iterdir())), sorted(report.files))

        asset = self.open()
        self.assertEqual((asset.GetTypeName(), Usd.ModelAPI(asset).GetKind()), ("SkelRoot", "component"))
        self.assertEqual((body_points(asset), material(asset)), (6, "red"))
        body = asset.GetChild("geo").GetChild("body")
        self.assertEqual(UsdSkel.BindingAPI(body).GetSkeletonRel().GetTargets(), [asset.GetPath().AppendChild("skel")])
        self.assertEqual(len(UsdSkel.BindingAPI(body).GetJointWeightsAttr().Get()), 6)

    def test_each_model_has_its_own_lods(self):
        self.build(self.publish_hero())
        asset = self.open()
        for model, lods in BODY_POINTS.items():
            for lod, count in lods.items():
                with self.subTest(model=model, lod=lod):
                    select(asset, model=model, lod=lod, color="blue")
                    weights = UsdSkel.BindingAPI(asset.GetChild("geo").GetChild("body")).GetJointWeightsAttr().Get()
                    self.assertEqual((body_points(asset), len(weights), material(asset)), (count, count, "blue"))

    def test_unloaded_asset_still_shows_its_kind_size_and_variants(self):
        self.build(self.publish_hero())
        asset = self.open(load=Usd.Stage.LoadNone)
        self.assertEqual(asset.GetChildren(), [])
        self.assertEqual(Usd.ModelAPI(asset).GetKind(), "component")
        self.assertEqual(Usd.ModelAPI(asset).GetAssetName(), "hero")
        sets = asset.GetVariantSets()
        menus = {name: sets.GetVariantSet(name).GetVariantNames() for name in sets.GetNames()}
        self.assertEqual(menus, {"color": ["blue", "red"], "lod": ["high", "low"], "model": ["clean", "damaged"]})
        self.assertEqual(
            [tuple(corner) for corner in UsdGeom.ModelAPI(asset).GetExtentsHint()][:2], [(0, 0, 0), (5, 1, 0)]
        )

    def test_opinion_on_the_class_reaches_every_copy(self):
        self.build(self.publish_hero())
        asset = self.open()
        asset.GetStage().CreateClassPrim("/__class__/hero").CreateAttribute("seen", Sdf.ValueTypeNames.Bool).Set(True)
        self.assertTrue(asset.GetAttribute("seen").Get())

    def test_files_are_relative_and_keep_the_units(self):
        self.build(self.publish_hero())
        payload = Sdf.Layer.OpenAsAnonymous(str(self.component / "payload.usda"))
        self.assertEqual(list(payload.subLayerPaths), ["./mtl.usda", "./rig.usda", "./geo.usda"])
        departments: list[Sdf.Layer] = []
        for name, department in (("mtl", "look"), ("rig", "rig"), ("geo", "model")):
            layer = Sdf.Layer.OpenAsAnonymous(str(self.component / f"{name}.usda"))
            self.assertEqual(list(layer.subLayerPaths), [f"../{department}/main/live/hero_live.usda"])
            departments.append(layer)
        entry = Sdf.Layer.OpenAsAnonymous(str(self.component / "hero_component.usda"))
        for layer in (entry, payload, *departments):
            info = layer.pseudoRoot
            self.assertEqual(
                (info.GetInfo("metersPerUnit"), layer.timeCodesPerSecond, layer.defaultPrim), (1, 25, "hero")
            )
        self.assertEqual(entry.GetPrimAtPath("/hero").payloadList.prependedItems[0].assetPath, "./payload.usda")

    def test_model_alone_is_enough(self):
        _, findings = self.build(ComponentPlan("hero", "hero_component", self.publish("model", model_export())))
        self.assertEqual(findings, [])
        self.assertEqual(self.open().GetTypeName(), "Xform")

    def test_model_published_again_shows_up_without_a_build(self):
        self.build(ComponentPlan("hero", "hero_component", self.publish("model", model_export())))
        self.assertEqual(body_points(self.open()), 6)
        self.publish("model", model_export({"clean": {"high": 9}}), version=2)
        self.assertEqual(body_points(self.open()), 9)

    def test_named_assembly_replaces_one_department(self):
        main = self.publish_hero()
        self.build(main)
        test_look = self.publish("look", look_export(color="blue"), line="test")
        frozen_model = self.folder / "asset" / "model" / "main" / "v001" / "hero.usda"
        test_folder = self.component.with_name("test")
        report = build_component(replace(main, geometry=frozen_model, look=test_look), test_folder)
        self.assertEqual(report.findings, [])

        self.publish("model", model_export({"clean": {"high": 9}}), version=2)
        self.assertEqual((body_points(self.open()), material(self.open())), (9, "red"))
        test = self.open(test_folder)
        self.assertEqual((body_points(test), material(test)), (6, "blue"))


class SetPieceTests(ComponentTestCase):
    """What a landscape is made of: rocks in several shapes, and thousands of them scattered by an instancer."""

    def build_from(self, model, look):
        plan = ComponentPlan(
            "hero",
            "hero_component",
            geometry=self.publish("model", model),
            look=self.publish("look", look),
            made_on={"look": {"geometry": self.version("model")}},
        )
        report, findings = self.build(plan)
        self.assertEqual((len(report.files), findings), (4, []))
        return self.open()

    def test_every_shape_of_a_menu_is_there_with_its_material(self):
        shapes = {f"rock{index}": index + 2 for index in range(1, 6)}
        variants = "\n".join(f'"{name}" {{\n{group(mesh("body", count))}\n}}' for name, count in shapes.items())
        choice = 'string geo = "rock1"'
        model = root(f'variantSet "geo" = {{\n{variants}\n}}', sets='"geo"', choices=choice)
        asset = self.build_from(model, look_export())
        self.assertEqual(asset.GetVariantSet("geo").GetVariantNames(), sorted(shapes))
        for name, count in shapes.items():
            select(asset, geo=name, color="blue")
            self.assertEqual((body_points(asset), material(asset)), (count, "blue"), name)

    def test_scattered_rocks_keep_their_places_and_their_material(self):
        def scatter(rock):
            return (
                f'def PointInstancer "body" {{\ndef Xform "shapes" {{\n{rock}\n}}\n'
                "rel prototypes = [</hero/geo/body/shapes/rock>]\nint[] protoIndices = [0, 0, 0]\n"
                "point3f[] positions = [(0, 0, 0), (5, 0, 0), (9, 0, 0)]\n}"
            )

        bound = (
            'def Mesh "rock" (\nprepend apiSchemas = ["MaterialBindingAPI"]\n) {\n'
            "rel material:binding = </hero/mtl/red>\n}"
        )
        surface = 'def Material "red" {\ntoken outputs:surface.connect = </hero/mtl/red/preview.outputs:surface>\n'
        shader = 'def Shader "preview" {\nuniform token info:id = "UsdPreviewSurface"\ntoken outputs:surface\n}\n}'
        look = root(f'def Scope "mtl" {{\n{surface}{shader}\n}}\n{group(scatter(bound))}')
        asset = self.build_from(root(group(scatter(mesh("rock", 4)))), look)

        stage, place = asset.GetStage(), asset.GetPath().AppendPath("geo/body")
        instancer = UsdGeom.PointInstancer(stage.GetPrimAtPath(place))
        rock = stage.GetPrimAtPath(place.AppendPath("shapes/rock"))
        self.assertEqual(instancer.GetPrototypesRel().GetTargets(), [rock.GetPath()])
        self.assertEqual(len(instancer.ComputeInstanceTransformsAtTime(0, 0)), 3)
        self.assertEqual(UsdShade.MaterialBindingAPI(rock).ComputeBoundMaterial()[0].GetPrim().GetName(), "red")
        size = UsdGeom.BBoxCache(0, ["default"]).ComputeWorldBound(asset).ComputeAlignedRange().GetSize()
        self.assertGreater(size[0], 9)


class WaitingTestCase(ComponentTestCase):
    def assert_waits(self, plan, code, file):
        """The build reports *code* on *file* and leaves the component already there untouched."""
        self.component.mkdir(parents=True, exist_ok=True)
        before = {path.name: path.read_bytes() for path in self.component.iterdir()}
        report = build_component(plan, self.component)
        self.assertEqual(report.files, [])
        blocking = [finding for finding in report.findings if finding.level is Level.BLOCKING]
        self.assertEqual([(finding.code, finding.where) for finding in blocking], [(code, str(file))])
        self.assertEqual({path.name: path.read_bytes() for path in self.component.iterdir()}, before)


class WaitingTests(WaitingTestCase):
    def test_missing_or_broken_file(self):
        plan = self.publish_hero()
        self.build(plan)
        absent = self.folder / "absent.usda"
        self.assert_waits(ComponentPlan("hero", "hero_component", plan.geometry, look=absent), "unreadable", absent)
        broken = self.folder / "broken.usda"
        broken.write_text("not usd", encoding="utf-8")
        self.assert_waits(ComponentPlan("hero", "hero_component", plan.geometry, look=broken), "unreadable", broken)

    def test_pointer_to_a_missing_version(self):
        plan = self.publish_hero()
        (self.folder / "asset" / "look" / "main" / "v001" / "hero.usda").unlink()
        self.assert_waits(plan, "root", plan.look)

    def test_model_waits_for_the_rig(self):
        plan = self.publish_hero()
        self.build(plan)
        denser = {**BODY_POINTS, "damaged": {"high": 5, "low": 4}}
        self.publish("model", model_export(denser), version=2)
        # The count alone is enough to see it: nobody said which model the rig was made on.
        self.assert_waits(replace(plan, made_on={}), "skinPoints", plan.rig)

        # Meanwhile the asset is held on the versions that go together.
        versions = {name: self.folder / "asset" / name / "main/v001/hero.usda" for name in ("model", "rig", "look")}
        held = replace(plan, geometry=versions["model"], rig=versions["rig"], look=versions["look"])
        self.assertEqual(self.build(held)[1], [])
        asset = self.open()
        select(asset, model="damaged", lod="low")
        self.assertEqual(body_points(asset), 3)

        self.publish("rig", rig_export(denser), version=2)
        new_model = {"geometry": self.version("model", 2)}
        self.assertEqual(self.build(replace(plan, made_on={"rig": new_model, "look": new_model}))[1], [])

    def test_removed_part_waits_for_the_look(self):
        geometry = self.publish("model", model_export())
        look = self.publish("look", look_export(part="cape"))
        self.assert_waits(ComponentPlan("hero", "hero_component", geometry, look=look), "missingPart", look)

    def test_rig_in_other_units(self):
        plan = self.publish_hero()
        text = plan.rig.read_text(encoding="utf-8")
        plan.rig.write_text(text.replace("metersPerUnit = 1", "metersPerUnit = 0.01"), encoding="utf-8")
        self.assert_waits(plan, "units", plan.rig)

    def test_use_now_builds_with_a_warning(self):
        geometry = self.publish("model", model_export())
        look = self.publish("look", look_export(part="cape"))
        made_on = {"look": {"geometry": self.version("model")}}
        plan = ComponentPlan("hero", "hero_component", geometry, look=look, made_on=made_on, use_now=True)
        report, findings = self.build(plan)
        self.assertEqual((len(report.files), findings), (4, [("warning", "missingPart")]))

    def test_warns_about_a_file_on_another_drive(self):
        plan = ComponentPlan("hero", "hero_component", self.publish("model", model_export()))
        with mock.patch("os.path.relpath", side_effect=ValueError):
            report, findings = self.build(plan)
        self.assertEqual((len(report.files), findings), (3, [("warning", "absolutePath")]))
        self.assertEqual(report.findings[0].where, str(plan.geometry))

    def test_new_part_without_weights_waits_for_the_rig(self):
        plan = self.publish_hero()
        self.publish("model", model_export(parts=("eyes", "hat")), version=2)
        self.assert_waits(plan, "newPart", plan.rig)
        self.assertEqual(self.build(replace(plan, use_now=True))[1], [("warning", "newPart")])

        # The rigger saw the hat and left it without weights: it is published as points, or it never moves.
        self.publish("rig", rig_export(), version=2)
        seen = {"geometry": self.version("model", 2)}
        self.assertEqual(self.build(replace(plan, made_on={**plan.made_on, "rig": seen}))[1], [("warning", "noSkin")])

    def test_new_part_is_only_a_warning_when_the_model_of_the_rig_is_unknown(self):
        plan = self.publish_hero()
        self.publish("model", model_export(parts=("eyes", "hat")), version=2)
        findings = self.build(replace(plan, made_on={"look": plan.made_on["look"]}))[1]
        self.assertEqual(findings, [("warning", "notCompared"), ("warning", "noSkin")])

    def test_new_part_under_a_group_that_is_rigid_does_not_wait(self):
        rigid = (
            'prepend apiSchemas = ["SkelBindingAPI"]\n) {\nrel skel:skeleton = </hero/skel>\n'
            'int[] primvars:skel:jointIndices = [0] (\ninterpolation = "constant"\nelementSize = 1\n)\n'
            'float[] primvars:skel:jointWeights = [1] (\ninterpolation = "constant"\nelementSize = 1\n)\n'
        )
        helmet = f'def Xform "helmet" (\n{rigid}}}\n'
        skeleton = 'def Skeleton "skel" {'
        plan = self.publish_hero()
        self.publish("rig", rig_export().replace(skeleton, helmet + skeleton), version=2)
        with_helmet = f'def Xform "helmet" {{\n{mesh("visor", 3)}\n}}\ndef Xform "geo" {{'
        self.publish("model", model_export().replace('def Xform "geo" {', with_helmet, 1), version=2)
        self.assertEqual(self.build(plan)[1], [])

        # USD does skin it, to one joint.
        asset = self.open()
        cache = UsdSkel.Cache()
        cache.Populate(UsdSkel.Root(asset), Usd.TraverseInstanceProxies())
        visor = asset.GetChild("helmet").GetChild("visor")
        self.assertTrue(cache.GetSkinningQuery(visor).IsRigidlyDeformed())

    def test_variant_set_without_a_default(self):
        plan = self.publish_hero()
        self.publish("model", model_export().replace('string model = "clean"', ""), version=2)
        # The rig repeats the set and still gives the default.
        self.assertEqual(self.build(plan)[1], [])
        self.publish("look", look_export().replace('string color = "red"', ""), version=2)
        report, findings = self.build(plan)
        self.assertEqual(findings, [("warning", "noDefaultVariant")])
        self.assertEqual(report.findings[0].where, str(plan.look))

    def test_name_and_folder_that_cannot_be_used(self):
        plan = self.publish_hero()
        with self.assertRaises(ValueError):
            build_component(ComponentPlan("1 hero", "hero_component", plan.geometry), self.component)
        with self.assertRaises(UsdFileError):
            build_component(plan, plan.geometry)


class SignatureTests(WaitingTestCase):
    """Changes that no count shows: only a comparison with the file a department was made on finds them."""

    def test_reordered_points_wait_for_the_rig(self):
        plan = self.publish_hero()
        reordered = model_export().replace("faceVertexIndices = [0, 1, 2]", "faceVertexIndices = [2, 1, 0]")
        self.publish("model", reordered, version=2)
        self.assert_waits(plan, "topology", plan.rig)

    def test_moved_points_do_not_wait(self):
        plan = self.publish_hero()
        self.publish("model", model_export().replace("(0, 0, 0)", "(0, 0, 7)"), version=2)
        self.assertEqual(self.build(plan)[1], [])

    def test_reordered_points_wait_for_the_groom(self):
        geometry = self.publish("model", model_export())
        groom = self.publish("groom", GROOM)
        made_on = {"groom": {"geometry": self.version("model")}}
        plan = ComponentPlan("hero", "hero_component", geometry, groom=groom, made_on=made_on)
        self.assertEqual(self.build(plan)[1], [])
        reordered = model_export().replace("faceVertexIndices = [0, 1, 2]", "faceVertexIndices = [2, 1, 0]")
        self.publish("model", reordered, version=2)
        self.assert_waits(plan, "topology", plan.groom)

    def test_renamed_uv_set_waits_for_the_look(self):
        uv_set = "texCoord2f[] primvars:st = [(0, 0)]\npoint3f[] points"
        geometry = self.publish("model", model_export().replace("point3f[] points", uv_set))
        look = self.publish("look", look_export())
        made_on = {"look": {"geometry": self.version("model")}}
        plan = ComponentPlan("hero", "hero_component", geometry, look=look, made_on=made_on)
        self.assertEqual(self.build(plan)[1], [])

        self.publish("model", model_export().replace("point3f[] points", uv_set.replace(":st", ":map1")), version=2)
        self.assert_waits(plan, "uvSets", look)
        both = f"{uv_set.replace(':st', ':map1')}".replace("point3f[] points", uv_set)
        self.publish("model", model_export().replace("point3f[] points", both), version=3)
        self.assertEqual(self.build(plan)[1], [])

    def test_changed_joints_wait_for_the_groom(self):
        def rig(*joints):
            matrices = ", ".join(["((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))"] * len(joints))
            names = ", ".join(f'"{joint}"' for joint in joints)
            one = "[((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))]"
            return rig_export().replace('["root"]', f"[{names}]").replace(one, f"[{matrices}]")

        hero = self.publish_hero()
        self.publish("rig", rig("root", "root/head"), version=2)
        groom = self.publish("groom", GROOM)
        sources = {"geometry": self.version("model"), "rig": self.version("rig", 2)}
        plan = replace(hero, groom=groom, made_on={**hero.made_on, "groom": sources})
        self.assertNotIn("joints", [code for _, code in self.build(plan)[1]])

        self.publish("rig", rig("root", "root/head", "root/head/jaw"), version=3)
        self.assertNotIn("joints", [code for _, code in self.build(plan)[1]])
        # A joint inserted in the chain changes the path of the ones below.
        self.publish("rig", rig("root", "root/neck", "root/neck/head"), version=4)
        self.assert_waits(plan, "joints", groom)

    def test_lods_added_to_a_part_do_not_wait_for_the_look(self):
        uv_set = "texCoord2f[] primvars:st = [(0, 0)]\npoint3f[] points"
        flat = root(group(mesh("body", 6)).replace("point3f[] points", uv_set))
        geometry = self.publish("model", flat)
        look = self.publish("look", look_export())
        made_on = {"look": {"geometry": self.version("model")}}
        plan = ComponentPlan("hero", "hero_component", geometry, look=look, made_on=made_on)
        self.publish("model", model_export().replace("point3f[] points", uv_set), version=2)
        self.assertEqual(self.build(plan)[1], [])
        self.publish("model", model_export(), version=3)
        self.assert_waits(plan, "uvSets", look)

    def test_warns_when_it_cannot_compare(self):
        plan = self.publish_hero()
        gone = {"geometry": self.folder / "gone.usda"}
        for made_on in ({}, {"rig": gone, "look": gone}):
            with self.subTest(made_on=made_on):
                report, findings = self.build(replace(plan, made_on=made_on))
                self.assertEqual(findings, [("warning", "notCompared")] * 2)
                self.assertEqual({finding.where for finding in report.findings}, {str(plan.rig), str(plan.look)})


class RetiredVariantTests(ComponentTestCase):
    MARK = 'customData = {\ndictionary retiredVariants = {\nstring[] model = ["damaged"]\n}\n}\n'

    def retire(self, export):
        return export.replace("prepend variantSets", f"{self.MARK}prepend variantSets", 1)

    def test_retired_variant_leaves_the_menu_and_still_loads(self):
        plan = self.publish_hero()
        self.publish("model", self.retire(model_export()), version=2)
        self.assertEqual(self.build(plan)[1], [])

        menu = self.open(load=Usd.Stage.LoadNone).GetVariantSet("model").GetVariantNames()
        self.assertEqual(menu, ["clean"])
        asset = self.open()
        self.assertEqual(list(asset.GetCustomDataByKey("retiredVariants")["model"]), ["damaged"])
        select(asset, model="damaged", lod="low")
        self.assertEqual(body_points(asset), 3)

    def test_the_plan_retires_a_variant_without_a_new_publish(self):
        plan = replace(self.publish_hero(), retired={"model": ["damaged", "gone"], "nothing": ["here"]})
        self.assertEqual(self.build(plan)[1], [])
        menu = self.open(load=Usd.Stage.LoadNone).GetVariantSet("model").GetVariantNames()
        self.assertEqual(menu, ["clean"])
        asset = self.open()
        marks = {name: list(names) for name, names in asset.GetCustomDataByKey("retiredVariants").items()}
        self.assertEqual(marks, {"model": ["damaged"]})
        select(asset, model="damaged", lod="low")
        self.assertEqual(body_points(asset), 3)

    def test_look_retires_its_own_variants(self):
        plan = self.publish_hero()
        mark = self.MARK.replace("model", "color").replace("damaged", "blue")
        look = look_export().replace("prepend variantSets", f"{mark}prepend variantSets", 1)
        self.publish("look", look, version=2)
        self.build(plan)
        self.assertEqual(self.open(load=Usd.Stage.LoadNone).GetVariantSet("color").GetVariantNames(), ["red"])
        asset = self.open()
        select(asset, color="blue")
        self.assertEqual(material(asset), "blue")

    def test_mark_repeated_by_the_rig_does_not_count(self):
        plan = self.publish_hero()
        self.publish("rig", self.retire(rig_export()), version=2)
        self.build(plan)
        menu = self.open(load=Usd.Stage.LoadNone).GetVariantSet("model").GetVariantNames()
        self.assertEqual(menu, ["clean", "damaged"])

    def test_retired_variant_never_makes_the_asset_wait(self):
        plan = self.publish_hero()
        denser = {**BODY_POINTS, "damaged": {"high": 8, "low": 7}}
        self.publish("model", self.retire(model_export(denser)), version=2)
        self.assertEqual(self.build(plan)[1], [])


class PlanTests(UsdSceneTestCase):
    def test_paths_start_from_the_folder_of_the_plan(self):
        plan = read_component_plan(
            {
                "name": "hero",
                "file_stem": "hero_component",
                "geometry": "model/hero.usda",
                "look": None,
                "made_on": {"rig": {"geometry": "model/v001/hero.usda"}},
            },
            self.folder,
        )
        made_on = {"rig": {"geometry": self.folder / "model/v001/hero.usda"}}
        self.assertEqual(
            plan, ComponentPlan("hero", "hero_component", self.folder / "model/hero.usda", made_on=made_on)
        )

    def test_plan_with_a_missing_or_unknown_key(self):
        complete = {"name": "hero", "file_stem": "hero_component", "geometry": "hero.usda"}
        documents = [{**complete, "model": "hero.usda"}]
        for made_on in ("hero.usda", {"model": {}}, {"rig": {"rig": "hero.usda"}}):
            documents.append({**complete, "made_on": made_on})
        for key in complete:
            documents.append({**complete, key: ""})
        for document in documents:
            with self.subTest(document=document), self.assertRaises(ValueError):
                read_component_plan(document, self.folder)


if __name__ == "__main__":
    unittest.main()

"""Each department gets its part of one native export, and the parts fit together again."""

from __future__ import annotations

import unittest

from flux_usd import DEPARTMENTS, UsdFileError, clean_file
from pxr import Sdf, Usd, UsdGeom, UsdShade, UsdSkel
from usd_scenes import CAMERA, CHARACTER, HEADER, UsdSceneTestCase, prim_paths, property_names


class DepartmentTests(UsdSceneTestCase):
    def test_every_department_has_one_named_root(self):
        for department, rules in DEPARTMENTS.items():
            with self.subTest(department=department):
                source = CAMERA if department == "camera" else CHARACTER
                _, layer = self.clean(source, department, name="jerome")
                self.assertEqual([prim.name for prim in layer.rootPrims], ["jerome"])
                root = layer.GetPrimAtPath("/jerome")
                self.assertEqual(layer.defaultPrim, "jerome")
                self.assertEqual(root.specifier, Sdf.SpecifierDef)
                self.assertEqual((root.typeName, root.kind), (rules.root_types[0], rules.kind))

    def test_model_keeps_the_geometry_only(self):
        report, layer = self.clean(CHARACTER, "model")
        self.assertEqual(
            prim_paths(layer), ["/hero", "/hero/geo", "/hero/geo/body", "/hero/geo/cape", "/hero/geo/door"]
        )
        self.assertEqual(
            property_names(layer, "/hero/geo/body"), ["faceVertexCounts", "faceVertexIndices", "points", "primvars:st"]
        )
        self.assertFalse(layer.GetPrimAtPath("/hero/geo/body").HasInfo("apiSchemas"))
        self.assertIn("SphereLight", {removal.what for removal in report.removed})

    def test_model_is_still(self):
        _, layer = self.clean(CHARACTER, "model")
        self.assertEqual(layer.ListAllTimeSamples(), [])
        self.assertEqual(layer.GetAttributeAtPath("/hero/geo/cape.points").default[1], (1, 0, 0))

    def test_look_keeps_materials_and_bindings(self):
        report, layer = self.clean(CHARACTER, "look")
        self.assertEqual(
            prim_paths(layer),
            [
                "/hero",
                "/hero/geo",
                "/hero/geo/body",
                "/hero/mtl",
                "/hero/mtl/skin",
                "/hero/mtl/skin/color",
                "/hero/mtl/skin/preview",
            ],
        )
        body = layer.GetPrimAtPath("/hero/geo/body")
        self.assertEqual((body.specifier, body.typeName), (Sdf.SpecifierOver, ""))
        self.assertEqual(property_names(layer, "/hero/geo/body"), ["material:binding"])
        self.assertEqual(body.GetInfo("apiSchemas").prependedItems, ["MaterialBindingAPI"])
        self.assertEqual(report.moved, {"/mtl": "/hero/mtl"})

    def test_links_follow_the_prims_that_moved(self):
        _, layer = self.clean(CHARACTER, "look", name="jerome")
        binding = layer.GetRelationshipAtPath("/jerome/geo/body.material:binding")
        surface = layer.GetAttributeAtPath("/jerome/mtl/skin.outputs:surface")
        self.assertEqual(binding.targetPathList.explicitItems, ["/jerome/mtl/skin"])
        self.assertEqual(surface.connectionPathList.explicitItems, ["/jerome/mtl/skin/preview.outputs:surface"])

    def test_rig_keeps_the_skeleton_and_the_skin(self):
        report, layer = self.clean(CHARACTER, "rig")
        self.assertEqual(prim_paths(layer), ["/hero", "/hero/geo", "/hero/geo/body", "/hero/skel"])
        self.assertEqual(
            property_names(layer, "/hero/geo/body"),
            ["primvars:skel:jointIndices", "primvars:skel:jointWeights", "skel:skeleton"],
        )
        self.assertNotIn("skel:animationSource", property_names(layer, "/hero/skel"))
        self.assertIn("BlendShape", {removal.what for removal in report.removed})

    def test_anim_keeps_what_moves(self):
        _, layer = self.clean(CHARACTER, "anim")
        self.assertEqual(
            prim_paths(layer),
            ["/hero", "/hero/geo", "/hero/geo/cape", "/hero/geo/door", "/hero/skel", "/hero/skel/Animation"],
        )
        self.assertEqual(property_names(layer, "/hero"), ["xformOp:translate", "xformOpOrder"])
        self.assertEqual(property_names(layer, "/hero/skel"), ["skel:animationSource"])
        self.assertEqual(layer.GetPrimAtPath("/hero/geo/cape").specifier, Sdf.SpecifierOver)

    def test_anim_keeps_the_pose_of_a_part_that_stays_still(self):
        _, layer = self.clean(CHARACTER, "anim")
        self.assertEqual(layer.GetAttributeAtPath("/hero/geo/door.xformOp:rotateY").default, 90)

    def test_camera_keeps_the_groups_that_place_it(self):
        _, layer = self.clean(CAMERA, "camera", name="cam")
        self.assertEqual(prim_paths(layer), ["/cam", "/cam/shotCam"])
        self.assertEqual(layer.ListTimeSamplesForPath("/cam.xformOp:translate"), [1, 10])

    def test_lone_camera_becomes_the_root(self):
        text = HEADER.format(root="hero_shotCam") + 'def Camera "hero_shotCam" ( kind = "assembly" ) {}\n'
        _, layer = self.clean(text, "camera", name="shotCam")
        root = layer.GetPrimAtPath("/shotCam")
        self.assertEqual((prim_paths(layer), root.typeName, root.kind), (["/shotCam"], "Camera", ""))

    def test_cleaning_twice_changes_nothing(self):
        for department in DEPARTMENTS:
            with self.subTest(department=department):
                _, once = self.clean(CAMERA if department == "camera" else CHARACTER, department)
                report, twice = self.clean(once.ExportToString(), department)
                self.assertEqual((report.removed, report.moved), ([], {}))
                self.assertEqual(once.ExportToString(), twice.ExportToString())


class StackTests(UsdSceneTestCase):
    """The department files on top of each other give the character back."""

    def stack(self, *departments):
        for department in departments:
            self.clean(CHARACTER, department)
        root = Sdf.Layer.CreateNew(str(self.folder / "publish" / "stack.usda"))
        root.subLayerPaths = [f"./{department}.usda" for department in departments]
        root.defaultPrim = "hero"
        return Usd.Stage.Open(root)

    def skinned_meshes(self, stage):
        root = UsdSkel.Root(stage.GetPrimAtPath("/hero"))
        self.assertTrue(root)
        cache = UsdSkel.Cache()
        cache.Populate(root, Usd.PrimDefaultPredicate)
        targets = []
        for binding in cache.ComputeSkelBindings(root, Usd.PrimDefaultPredicate):
            targets += [str(target.GetPrim().GetPath()) for target in binding.GetSkinningTargets()]
        return targets

    def test_character_is_whole(self):
        stage = self.stack("look", "rig", "model")
        body = stage.GetPrimAtPath("/hero/geo/body")
        self.assertEqual(len(UsdGeom.Mesh(body).GetPointsAttr().Get()), 3)
        material, _ = UsdShade.MaterialBindingAPI(body).ComputeBoundMaterial()
        self.assertEqual(str(material.GetPath()), "/hero/mtl/skin")
        self.assertEqual(self.skinned_meshes(stage), ["/hero/geo/body"])

    def test_animation_drives_the_skeleton_of_the_rig(self):
        stage = self.stack("anim", "rig", "model")
        query = UsdSkel.Cache()
        root = UsdSkel.Root(stage.GetPrimAtPath("/hero"))
        query.Populate(root, Usd.PrimDefaultPredicate)
        skeleton = query.GetSkelQuery(UsdSkel.Skeleton(stage.GetPrimAtPath("/hero/skel")))
        self.assertEqual(skeleton.ComputeJointSkelTransforms(10)[0].ExtractTranslation(), (0, 7, 0))

    def test_cached_points_are_not_skinned_again(self):
        cached = CHARACTER.replace("point3f[] points = [", "point3f[] points.timeSamples = { 1: [", 1).replace(
            "(0, 1, 0)]\n            texCoord2f", "(0, 1, 0)] }\n            texCoord2f", 1
        )
        stage = self.stack("rig", "model")
        self.assertEqual(self.skinned_meshes(stage), ["/hero/geo/body"])

        self.clean(cached, "anim")
        stage.GetRootLayer().subLayerPaths.insert(0, "./anim.usda")
        self.assertEqual(self.skinned_meshes(stage), [])


class RootTests(UsdSceneTestCase):
    def test_several_groups_go_under_a_new_root(self):
        mesh = '{ def Mesh "m" { point3f[] points = [(0, 0, 0)] } }\n'
        text = HEADER.format(root="hero") + f'def Xform "hero" {mesh}def Xform "sword" {mesh}'
        report, layer = self.clean(text, "model")
        self.assertEqual(prim_paths(layer), ["/hero", "/hero/hero", "/hero/hero/m", "/hero/sword", "/hero/sword/m"])
        self.assertEqual(report.moved, {"/hero": "/hero/hero", "/sword": "/hero/sword"})

    def test_lone_mesh_goes_under_a_new_root(self):
        text = HEADER.format(root="hero") + 'def Mesh "hero" { point3f[] points = [(0, 0, 0)] }\n'
        _, layer = self.clean(text, "model")
        self.assertEqual(prim_paths(layer), ["/hero", "/hero/hero"])

    def test_materials_alone_stay_on_their_shelf(self):
        text = HEADER.format(root="materials") + 'def Scope "materials" { def Material "skin" {} }\n'
        _, layer = self.clean(text, "look")
        self.assertEqual(prim_paths(layer), ["/hero", "/hero/materials", "/hero/materials/skin"])

    def test_instances_still_find_their_source(self):
        text = (
            HEADER.format(root="export")
            + """
over "MayaExportedInstanceSources" { def Xform "box" { def Mesh "boxShape" { point3f[] points = [(0, 0, 0)] } } }
def Xform "export"
{
    def Xform "box1" ( instanceable = true; prepend references = </MayaExportedInstanceSources/box> ) {}
}
"""
        )
        report, _ = self.clean(text, "model")
        stage = Usd.Stage.Open(report.result)
        found = [
            str(prim.GetPath()) for prim in stage.Traverse(Usd.TraverseInstanceProxies()) if prim.IsA(UsdGeom.Mesh)
        ]
        self.assertEqual(found, ["/hero/box1/boxShape"])

    def test_name_must_be_a_prim_name(self):
        with self.assertRaises(ValueError):
            self.clean(CHARACTER, "model", name="old-tree")


VARIANTS = (
    HEADER.format(root="hero")
    + """
def Xform "hero" (
    prepend variantSets = ["look", "size"]
    variants = { string look = "red"; string size = "big" }
)
{
    def Mesh "body" { point3f[] points = [(0, 0, 0)] }
    def Material "red" {}
    def Material "blue" {}

    variantSet "look" = {
        "blue" { over "body" { rel material:binding = </hero/blue> } }
        "red" { over "body" { rel material:binding = </hero/red> } }
    }
    variantSet "size" = {
        "big" { over "body" { point3f[] points = [(9, 9, 9)] } }
        "small" { over "body" { point3f[] points = [(1, 1, 1)] } }
    }
}
"""
)


class VariantTests(UsdSceneTestCase):
    def variant_sets(self, layer, name):
        return {key: sorted(spec.variants.keys()) for key, spec in layer.GetPrimAtPath(name).variantSets.items()}

    def test_look_keeps_its_variants_and_drops_the_geometry_ones(self):
        report, layer = self.clean(VARIANTS, "look", name="jerome")
        self.assertEqual(self.variant_sets(layer, "/jerome"), {"look": ["blue", "red"]})
        stage = Usd.Stage.Open(report.result)
        root = stage.GetPrimAtPath("/jerome")
        self.assertEqual(root.GetVariantSets().GetNames(), ["look"])
        root.GetVariantSet("look").SetVariantSelection("blue")
        binding = stage.GetPrimAtPath("/jerome/body").GetRelationship("material:binding")
        self.assertEqual(binding.GetTargets(), ["/jerome/blue"])

    def test_model_keeps_the_geometry_of_every_variant(self):
        _, layer = self.clean(VARIANTS, "model")
        self.assertEqual(layer.GetAttributeAtPath("/hero{size=small}body.points").default[0], (1, 1, 1))
        self.assertIsNone(layer.GetRelationshipAtPath("/hero{look=blue}body.material:binding"))

    def test_a_shot_layer_does_not_choose_the_variants_of_the_asset(self):
        menu = 'kind = "assembly"\n    variants = { string model = "damaged" }'
        chosen = CHARACTER.replace('kind = "assembly"', menu, 1)
        self.assertNotEqual(chosen, CHARACTER)
        report, layer = self.clean(chosen, "anim")
        self.assertEqual(dict(layer.GetPrimAtPath("/hero").variantSelections), {})
        self.assertIn("choice of the variant model", {removal.what for removal in report.removed})

    def test_look_keeps_the_choice_of_its_own_menu(self):
        _, layer = self.clean(VARIANTS, "look")
        self.assertEqual(dict(layer.GetPrimAtPath("/hero").variantSelections), {"look": "red"})


class FileTests(UsdSceneTestCase):
    def test_source_is_never_modified(self):
        source = self.write(CHARACTER)
        before = source.read_bytes()
        self.clean(CHARACTER, "look")
        self.assertEqual(source.read_bytes(), before)

    def test_result_cannot_be_the_source(self):
        source = self.write(CHARACTER)
        with self.assertRaises(ValueError):
            clean_file(source, source, DEPARTMENTS["model"], "hero", 25)

    def test_unreadable_file(self):
        with self.assertRaises(UsdFileError):
            self.clean("not usd", "model")

    def test_paths_are_relative_to_the_result(self):
        self.write("", "textures/skin.png")
        _, layer = self.clean(CHARACTER, "look")
        self.assertEqual(self.texture(layer), "../textures/skin.png")

        absolute = (self.folder / "textures" / "skin.png").as_posix()
        _, layer = self.clean(CHARACTER.replace("textures/skin.png", absolute), "look")
        self.assertEqual(self.texture(layer), "../textures/skin.png")

    def texture(self, layer):
        return layer.GetAttributeAtPath("/hero/mtl/skin/color.inputs:file").default.path

    def test_sublayers_are_merged(self):
        self.write(CHARACTER, "content.usda")
        text = HEADER.format(root="hero").replace("(\n", "(\n    subLayers = [@./content.usda@]\n", 1)
        report, layer = self.clean(text, "rig")
        self.assertEqual(prim_paths(layer), ["/hero", "/hero/geo", "/hero/geo/body", "/hero/skel"])
        self.assertEqual(list(layer.subLayerPaths), [])
        self.assertTrue(report.removed)

    def test_still_file_takes_the_rate_of_the_project(self):
        text = CHARACTER.replace("= 25", "= 24")
        _, model = self.clean(text, "model")
        _, anim = self.clean(text, "anim")
        self.assertEqual((model.timeCodesPerSecond, model.framesPerSecond), (25, 25))
        self.assertEqual((anim.timeCodesPerSecond, anim.framesPerSecond), (24, 24))

    def test_colour_space_is_shared_inside_a_material(self):
        """Houdini writes it on the MaterialX image and not on the preview it derives from it."""
        text = CHARACTER.replace('            token inputs:sourceColorSpace = "sRGB"\n', "").replace(
            'def Shader "preview"\n',
            'def Shader "mtlx" { asset inputs:file = @textures/skin.png@ ( colorSpace = "srgb_texture" ) }\n'
            '        def Shader "preview"\n',
        )
        _, layer = self.clean(text, "look")
        self.assertEqual(layer.GetAttributeAtPath("/hero/mtl/skin/color.inputs:sourceColorSpace").default, "sRGB")

    def test_colour_space_is_deduced_from_the_materialx_node(self):
        def color_space(node, file):
            shader = f'def Shader "mtlx" {{ uniform token info:id = "{node}"\n asset inputs:file = @{file}@\n }}'
            text = CHARACTER.replace('def Shader "preview"', f'{shader}\n def Shader "preview"', 1)
            _, layer = self.clean(text, "look")
            attribute = layer.GetAttributeAtPath("/hero/mtl/skin/mtlx.inputs:file")
            return attribute.GetInfo("colorSpace") if attribute.HasInfo("colorSpace") else ""

        self.assertEqual(color_space("ND_image_color3", "skin.<UDIM>.jpg"), "srgb_texture")
        self.assertEqual(color_space("ND_image_float", "rough.<UDIM>.exr"), "raw")
        self.assertEqual(color_space("ND_image_color3", "skin.exr"), "", "either one: the artist has to say")


if __name__ == "__main__":
    unittest.main()

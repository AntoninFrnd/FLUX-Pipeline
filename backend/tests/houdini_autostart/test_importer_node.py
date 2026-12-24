"""FLUX Import reads the folders of the project: its menus and its file, with FLUX closed."""

from __future__ import annotations

import re
import shutil
import sys
import types
from unittest import mock

from dcc.houdini.hda import flux_importer_hda
from tests.houdini_autostart._hda_node import Node, NodeTestCase

RIG = "assets/char/dingo/rig/rigging/main"
ANIM = "shots/010/0020/anim/animation/main"


class ImporterNodeTestCase(NodeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.served = self.module(flux_importer_hda._MODULE_FUNCTIONS)
        self.served["usd_content"] = lambda file: (False, "/assets/dingo")       # test_project_reader

    def menu(self, name: str, node: Node) -> list[str]:
        """The values of a menu, without their labels."""
        return self.served["menu_" + name](node)[::2]


class PublishTests(ImporterNodeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.live = self.file(f"{RIG}/live/dingo_live.usda")
        self.file(f"{RIG}/v001/dingo_v001.usda")
        self.shot_file = self.file(f"{ANIM}/v002/anim_v002.abc")
        self.node = Node(project="proj", source_mode="tokens", flux_kind="asset", flux_type="char",
                         flux_name="dingo", flux_step="rig", flux_task="rigging", flux_variant="main",
                         flux_version="live", prim_auto=1)

    def test_each_menu_lists_what_is_under_the_choices_above_it(self) -> None:
        self.assertEqual(self.menu("project", self.node), ["proj"])
        self.assertEqual(self.menu("type", self.node), ["char"])
        self.assertEqual(self.menu("name", self.node), ["dingo"])
        self.assertEqual(self.menu("task", self.node), ["rigging"])
        self.assertEqual(self.menu("version", self.node), ["live", "v001"])
        self.assertEqual(self.served["menu_name"](Node(project="proj")), ["", "choisis un type"])
        self.assertEqual(self.served["menu_type"](Node(project="gone")), ["", "projet introuvable"])

    def test_the_file_of_the_choices_is_loaded(self) -> None:
        self.served["resolve_path"](self.node)
        self.assertEqual(self.node.values("resolved_path", "prim_path", "as_sublayer"),
                         (self.live, "/assets/dingo", 0))

        self.node.parm("flux_version").set("v009")
        self.served["resolve_path"](self.node)
        self.assertEqual(self.node.evalParm("resolved_path"), "")
        self.assertIn("v009", self.node.evalParm("status_msg"))

    def test_open_in_with_a_sequence_shows_the_fields_of_a_shot(self) -> None:
        node = Node(project="proj", source_mode="tokens", flux_seq="010", flux_shot="0020", flux_step="anim",
                    flux_task="animation", flux_variant="main", flux_version="v002")
        self.served["resolve_path"](node)
        self.assertEqual(node.values("flux_kind", "resolved_path"), ("shot", self.shot_file))

    def test_asset_to_shot_takes_a_step_that_exists(self) -> None:
        self.node.parm("flux_kind").set("shot")
        self.node.parm("flux_seq").set("010")
        self.node.parm("flux_shot").set("0020")
        self.served["on_kind_change"](self.node)
        self.assertEqual(self.node.values("flux_step", "flux_task"), ("anim", "animation"))

    def test_a_project_out_of_reach_keeps_the_import_and_the_choices(self) -> None:
        self.node.parm("resolved_path").set(self.live)
        self.node.parm("lib_item").set("component:dingo")
        shutil.rmtree(self.project)
        for callback in ("resolve_path", "on_kind_change", "on_lib_filter"):
            self.served[callback](self.node)
        self.assertEqual(self.node.values("resolved_path", "flux_step", "lib_item"),
                         (self.live, "rig", "component:dingo"))
        self.assertIn("introuvable", self.node.evalParm("status_msg"))

    def test_a_free_path_must_exist(self) -> None:
        node = Node(source_mode="file", free_path=self.live)
        self.served["resolve_path"](node)
        self.assertEqual(node.evalParm("resolved_path"), self.live)
        node.parm("free_path").set("/nowhere/x.abc")
        self.served["resolve_path"](node)
        self.assertEqual(node.evalParm("resolved_path"), "")

    def test_a_copy_beside_the_scene_replaces_no_file(self) -> None:
        scene_folder = self.projects / "scene"
        self.node.parm("resolved_path").set(self.shot_file)
        hou = types.SimpleNamespace(
            text=types.SimpleNamespace(expandString=lambda text: text.replace("$HIP", str(scene_folder))))
        with mock.patch.dict(sys.modules, {"hou": hou}):
            self.served["copy_to_scene"](self.node)
            self.assertEqual(self.node.evalParm("resolved_path"), "$HIP/sourceimages/anim_v002.abc")
            self.node.parm("resolved_path").set(self.shot_file)
            self.served["copy_to_scene"](self.node)
        self.assertEqual(self.node.evalParm("resolved_path"), "$HIP/sourceimages/anim_v002_1.abc")
        self.assertEqual(len(list((scene_folder / "sourceimages").iterdir())), 2)


class AssembledTests(ImporterNodeTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.file("assets/char/dingo/usd/asset_dingo.usda")
        self.file("assets/props/box/usd/asset_box.usda")
        self.file("assets/set/park/usd/set_park.usda")
        for seq in ("010", "020"):
            self.file(f"shots/{seq}/0010/usd/shot_{seq}_0010.usda")

    def node(self, **values: object) -> Node:
        return Node(**{"project": "proj", "source_mode": "library", "lib_kind": "asset", **values})

    def test_elements_are_filtered_and_none_is_picked_for_the_artist(self) -> None:
        self.assertEqual(self.menu("lib_item", self.node()), ["", "component:box", "component:dingo"])
        self.assertEqual(self.menu("lib_item", self.node(lib_type="char")), ["", "component:dingo"])
        self.assertEqual(self.menu("lib_item", self.node(lib_kind="decor")), ["", "assembly:park"])
        self.assertEqual(self.menu("lib_item", self.node(lib_kind="shot", lib_seq="020")), ["", "shot:020/0010"])
        self.assertEqual(self.menu("lib_type", self.node()), ["", "char", "props"])
        self.assertEqual(self.menu("lib_seq", self.node()), ["", "010", "020"])

    def test_a_filter_clears_only_an_element_it_hides(self) -> None:
        node = self.node(lib_kind="shot", lib_item="component:dingo")
        self.served["on_lib_filter"](node)
        self.assertEqual(node.evalParm("lib_item"), "")
        node = self.node(lib_type="char", lib_item="component:dingo")
        self.served["on_lib_filter"](node)
        self.assertEqual(node.evalParm("lib_item"), "component:dingo")

    def test_open_in_puts_the_filters_on_the_element(self) -> None:
        node = self.node(lib_type="props", lib_item="component:dingo")
        self.served["resolve_path"](node)
        self.assertEqual(node.evalParm("lib_type"), "char")

    def test_a_shot_is_loaded_as_a_whole_scene(self) -> None:
        node = self.node(lib_item="shot:020/0010", prim_path="/assets/dingo")
        self.served["resolve_path"](node)
        self.assertEqual(node.values("lib_kind", "as_sublayer", "prim_path"), ("shot", 1, "/assets/dingo"))
        self.assertTrue(str(node.evalParm("resolved_path")).endswith("/usd/shot_020_0010.usda"))


class BuildTests(ImporterNodeTestCase):
    def test_every_menu_and_button_of_the_node_exists_in_its_code(self) -> None:
        code = flux_importer_hda._build_code("x.hda")
        compile(code, "build", "exec")
        interface = code.replace(repr(flux_importer_hda._MODULE_FUNCTIONS), "")
        called = set(re.findall(r'"(menu_[a-z_]+)"', interface))
        called |= set(re.findall(r"hou\.phm\(\)\.([a-z_]+)\(", interface))
        self.assertIn("menu_lib_item", called)
        self.assertEqual(called - set(self.served), set())

    def test_the_node_never_calls_flux(self) -> None:
        self.assertNotIn("urllib", flux_importer_hda._MODULE_FUNCTIONS)

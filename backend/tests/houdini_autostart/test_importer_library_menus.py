# 2026-09-19: the USD library source of FLUX Import had one menu mixing components,
# decors and shots. It now goes Kind -> Type (assets) / Sequence (shots) -> Element.
# ADR 0097: the token source is an entity (asset type/name or shot [ep]/seq/shot) + step/task/variant/version.

from __future__ import annotations

import unittest

from dcc.houdini.hda import flux_importer_hda

_ITEMS = [
    {"key": "component:dingo", "name": "dingo", "label": "Component  dingo", "kind": "asset",
     "type": "char", "seq": "", "versions": ["live"]},
    {"key": "component:box", "name": "box", "label": "Component  box", "kind": "asset",
     "type": "props", "seq": "", "versions": ["live"]},
    {"key": "assembly:park", "name": "park", "label": "Assembly  park", "kind": "decor",
     "type": "set", "seq": "", "versions": ["live"]},
    {"key": "shot:010/0010", "name": "0010", "label": "Shot  010 0010", "kind": "shot",
     "type": "", "seq": "010", "versions": ["live"]},
    {"key": "shot:020/0010", "name": "0010", "label": "Shot  020 0010", "kind": "shot",
     "type": "", "seq": "020", "versions": ["live"]},
]

_TOKENS = {
    "type": ["char", "props"], "name": {"dingo": "char", "box": "props", "hero": "char"},
    "step": ["geo", "rig"], "step_shot": ["anim", "lighting"], "ep": ["001"],
    "seq": {"010": "001", "020": None}, "shot": {"010/0010": {}, "010/0020": {}, "020/0010": {}},
    "tasks": {"asset": {"geo": ["main"], "rig": ["main", "face"]}, "shot": {"anim": ["main", "block"]}},
}


class _Parm:
    def __init__(self, value):
        self.value = value

    def eval(self):
        return self.value

    def evalAsString(self):
        return self.value

    def set(self, value):
        self.value = value


class _Node:
    def __init__(self, **values):
        self.parms = {k: _Parm(v) for k, v in values.items()}

    def parm(self, name):
        return self.parms.get(name)

    def value(self, name):
        return self.parms[name].value


def _module() -> dict:
    ns: dict = {}
    exec(flux_importer_hda._MODULE_FUNCTIONS, ns)
    ns["_library"] = lambda node: _ITEMS
    ns["_apply"] = lambda node, r: None
    ns["_get"] = lambda *a, **kw: {"ok": True}
    ns["_tokens"] = lambda node: _TOKENS
    return ns


def _node(**over) -> _Node:
    base = dict(project="p", source_mode="library", lib_kind="asset", lib_type="", lib_seq="",
                lib_item="", lib_version="live", status_msg="")
    base.update(over)
    return _Node(**base)


class LibraryMenus(unittest.TestCase):
    def test_elements_are_filtered_by_kind_and_type(self) -> None:
        ns = _module()
        # Nothing picked by default (2026-09-26): an empty choice comes first.
        pick = ["", "(choisir un element)"]
        self.assertEqual(ns["menu_lib_item"](_node()), pick + ["component:box", "box", "component:dingo", "dingo"])
        self.assertEqual(ns["menu_lib_item"](_node(lib_type="char")), pick + ["component:dingo", "dingo"])
        self.assertEqual(ns["menu_lib_item"](_node(lib_kind="decor")), pick + ["assembly:park", "park"])
        self.assertEqual(ns["menu_lib_type"](_node()), ["", "Tous", "char", "char", "props", "props"])

    def test_shots_are_filtered_by_sequence(self) -> None:
        ns = _module()
        self.assertEqual(ns["menu_lib_seq"](_node(lib_kind="shot")), ["", "Toutes", "010", "010", "020", "020"])
        self.assertEqual(ns["menu_lib_item"](_node(lib_kind="shot", lib_seq="020")),
                         ["", "(choisir un element)", "shot:020/0010", "0010"])

    def test_changing_the_type_never_picks_an_element(self) -> None:
        # 2026-09-26: the element no longer matching is cleared, nothing is chosen.
        ns = _module()
        node = _node(lib_kind="shot", lib_item="component:dingo")
        ns["on_lib_filter"](node)
        self.assertEqual(node.value("lib_item"), "")
        node = _node(lib_type="char", lib_item="component:dingo")
        ns["on_lib_filter"](node)
        self.assertEqual(node.value("lib_item"), "component:dingo")

    def test_open_in_sets_the_filters_from_the_element(self) -> None:
        # "Open in" only sets lib_item: resolve puts Type / Classe / Sequence in line.
        ns = _module()
        node = _node(lib_kind="asset", lib_type="props", lib_item="shot:020/0010")
        ns["resolve_path"](node)
        self.assertEqual((node.value("lib_kind"), node.value("lib_type"), node.value("lib_seq")),
                         ("shot", "", ""))
        node = _node(lib_type="props", lib_item="component:dingo")
        ns["resolve_path"](node)
        self.assertEqual(node.value("lib_type"), "char")

    def test_every_menu_and_callback_of_the_build_exists_in_the_module(self) -> None:
        # Live 2026-09-19: menu_lib_version had been dropped, the Version menu failed.
        import re

        ns = _module()
        code = flux_importer_hda._build_code("x.hda", flux_importer_hda.PYTHON_MODULE)
        called = set(re.findall(r'"(menu_[a-z_]+)"', code)) | set(re.findall(r"hou\.phm\(\)\.([a-z_]+)\(", code))
        self.assertIn("menu_lib_version", called)
        self.assertEqual(sorted(n for n in called if n not in ns), [])
        self.assertEqual(ns["menu_lib_version"](_node(lib_item="component:dingo")), ["live", "live"])

    def test_the_build_adds_the_filter_menus(self) -> None:
        code = flux_importer_hda._build_code("x.hda", flux_importer_hda.PYTHON_MODULE)
        compile(code, "build", "exec")
        for parm in ('"lib_kind"', '"lib_type"', '"lib_seq"', '"lib_item"'):
            self.assertIn(parm, code)
        self.assertLess(code.index('"lib_kind"'), code.index('"lib_item"'))
        compile(flux_importer_hda.PYTHON_MODULE, "bootstrap", "exec")
        self.assertIn("on_lib_filter", flux_importer_hda.PYTHON_MODULE)



def _tok_node(**over) -> _Node:
    base = dict(project="p", source_mode="tokens", flux_kind="asset", flux_type="", flux_name="",
                flux_ep="", flux_seq="", flux_shot="", flux_step="", flux_task="",
                flux_variant="main", flux_version="live", status_msg="")
    base.update(over)
    return _Node(**base)


class TokenMenus(unittest.TestCase):
    """ADR 0097 entity menus of the token source."""

    def test_names_follow_the_type(self) -> None:
        ns = _module()
        self.assertEqual(ns["menu_name"](_tok_node(flux_type="char")), ["dingo", "dingo", "hero", "hero"])
        self.assertEqual(len(ns["menu_name"](_tok_node())), 6)

    def test_shot_menus_follow_ep_and_seq(self) -> None:
        ns = _module()
        self.assertEqual(ns["menu_seq"](_tok_node(flux_ep="001")), ["010", "010"])
        self.assertEqual(ns["menu_shot"](_tok_node(flux_seq="010")), ["0010", "0010", "0020", "0020"])
        self.assertEqual(ns["menu_ep"](_tok_node()), ["", "(aucun)", "001", "001"])

    def test_steps_and_tasks_follow_the_kind(self) -> None:
        ns = _module()
        self.assertEqual(ns["menu_step"](_tok_node()), ["geo", "geo", "rig", "rig"])
        self.assertEqual(ns["menu_step"](_tok_node(flux_kind="shot")), ["anim", "anim", "lighting", "lighting"])
        self.assertEqual(ns["menu_task"](_tok_node(flux_step="rig")), ["main", "main", "face", "face"])
        self.assertEqual(ns["menu_task"](_tok_node(flux_kind="shot", flux_step="anim")),
                         ["main", "main", "block", "block"])

    def test_resolve_sends_only_the_kind_shown(self) -> None:
        ns = _module()
        calls = []
        ns["_get"] = lambda path, **kw: calls.append((path, kw)) or {"ok": True}
        node = _tok_node(flux_type="char", flux_name="hero", flux_seq="010", flux_shot="0010",
                         flux_step="anim", flux_task="main", flux_version="v002")
        ns["resolve_path"](node)
        # a seq on the node (Open in) switches it to a shot: type / name are not sent
        self.assertEqual(node.value("flux_kind"), "shot")
        path, kw = calls[-1]
        self.assertEqual(path, "/dcc/houdini/importer/resolve")
        self.assertEqual((kw["type"], kw["name"], kw["seq"], kw["shot"], kw["version"]),
                         ("", "", "010", "0010", "v002"))

    def test_changing_the_kind_resets_step_and_task(self) -> None:
        ns = _module()
        node = _tok_node(flux_kind="shot", flux_step="geo", flux_task="main")
        ns["on_kind_change"](node)
        self.assertEqual((node.value("flux_step"), node.value("flux_task")), ("anim", "main"))


if __name__ == "__main__":
    unittest.main()

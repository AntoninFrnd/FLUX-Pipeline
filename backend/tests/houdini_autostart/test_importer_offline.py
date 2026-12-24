"""An importer whose FLUX does not answer keeps the file it already shows."""

from __future__ import annotations

import unittest
from unittest import mock
from urllib.error import URLError

from dcc.houdini.hda import flux_importer_hda


class _Parm:
    def __init__(self, value: str = "") -> None:
        self.value = value

    def eval(self) -> str:
        return self.value

    def evalAsString(self) -> str:
        return str(self.value)

    def set(self, value: str) -> None:
        self.value = value


class _Node:
    """Fake importer: every parameter exists."""

    def __init__(self, **values: str) -> None:
        self.parms = {name: _Parm(value) for name, value in values.items()}

    def parm(self, name: str) -> _Parm:
        return self.parms.setdefault(name, _Parm())

    def evalParm(self, name: str) -> str:
        return self.parm(name).eval()


class ImporterOffline(unittest.TestCase):
    def test_resolve_without_flux_keeps_the_import(self) -> None:
        served: dict = {}
        exec(flux_importer_hda._MODULE_FUNCTIONS, served)
        self.addCleanup(served["_ask_again"])           # a closed FLUX is remembered by the session
        node = _Node(project="proj", source_mode="tokens", resolved_path="/p/hero.usda")

        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            served["resolve_path"](node)

        self.assertEqual(node.evalParm("resolved_path"), "/p/hero.usda")
        self.assertIn("FLUX injoignable", node.evalParm("status_msg"))

    def test_a_scene_full_of_nodes_waits_once_for_a_closed_flux(self) -> None:
        modules: list[dict] = [{}, {}]
        for module in modules:
            exec(flux_importer_hda._MODULE_FUNCTIONS, module)
        self.addCleanup(modules[0]["_ask_again"])
        node = _Node(project="proj", source_mode="tokens", flux_step="rig", resolved_path="/p/hero.usda")

        with mock.patch("urllib.request.urlopen", side_effect=URLError("refused")) as asked:
            for module in modules:
                module["resolve_path"](node, opening=True)
                self.assertEqual(module["menu_step"](node), ["", "FLUX offline"])
            self.assertEqual(asked.call_count, 1)
            modules[1]["resolve_path"](node)            # the button always asks
            self.assertEqual(asked.call_count, 2)

    def test_a_menu_without_flux_never_empties_a_choice(self) -> None:
        served: dict = {}
        exec(flux_importer_hda._MODULE_FUNCTIONS, served)
        self.addCleanup(served["_ask_again"])
        node = _Node(project="proj", source_mode="library", lib_item="component:hero", flux_step="rig")

        with mock.patch("urllib.request.urlopen", side_effect=URLError("refused")):
            served["on_lib_filter"](node)
            served["on_kind_change"](node)

        self.assertEqual((node.evalParm("lib_item"), node.evalParm("flux_step")), ("component:hero", "rig"))


if __name__ == "__main__":
    unittest.main()

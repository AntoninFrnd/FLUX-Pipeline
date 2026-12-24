"""Native USD import of Houdini: the node added depends on the open network. Houdini is faked."""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path
from unittest import mock

MODULE = "dcc.houdini.houdini_usd_native_import"
SHARED = "dcc.houdini.houdini_usd_native_export"


class _HouError(Exception):
    def instanceMessage(self):
        return str(self)


class _Network:
    def __init__(self, path, category):
        self._path, self._category = path, category
        self.nodes: list[_Network] = []
        self.parms: dict[str, mock.MagicMock] = {}
        self.destroyed = False

    def path(self):
        return self._path

    def name(self):
        return self._path.rsplit("/", 1)[-1]

    def childTypeCategory(self):
        return self._category

    def createNode(self, node_type, name):
        # Houdini numbers a name already taken.
        taken = sum(node.name().startswith(name) for node in self.nodes)
        child = _Network(f"{self._path}/{name}{taken or ''}", "Sop" if node_type == "geo" else None)
        child.node_type = node_type
        self.nodes.append(child)
        return child

    def parm(self, name):
        return self.parms.setdefault(name, mock.MagicMock())

    def setUserData(self, key, value):
        self.user_data = {key: value}

    def moveToGoodPosition(self):
        pass

    def destroy(self):
        self.destroyed = True


class NativeImportTest(unittest.TestCase):
    def setUp(self):
        self.hou = mock.MagicMock()
        self.hou.Error = _HouError
        self.hou.isUIAvailable.return_value = False
        self.hou.text.variableName.side_effect = lambda name: name.replace(" ", "_")
        self.hou.lopNodeTypeCategory.return_value = "Lop"
        self.hou.sopNodeTypeCategory.return_value = "Sop"
        self.hou.objNodeTypeCategory.return_value = "Object"
        patcher = mock.patch.dict(sys.modules, {"hou": self.hou})
        patcher.start()
        self.addCleanup(patcher.stop)
        sys.modules.pop(SHARED, None)
        sys.modules.pop(MODULE, None)
        self.module = importlib.import_module(MODULE)
        self.file = Path(__file__).as_posix()
        # A scene outside any project keeps the path as it is.
        self.hou.text.expandString.side_effect = lambda path: path
        self.hou.getenv.return_value = ""

    def _open(self, path, category):
        network = _Network(path, category)
        self.hou.pwd.return_value = network
        return network

    def test_lops_get_one_reference_per_import_on_its_own_prim(self):
        network = self._open("/stage", "Lop")

        first = self.module.import_usd(self.file, "hero prop")
        second = self.module.import_usd(self.file, "hero prop")

        self.assertEqual([first, second], [["/stage/hero_prop"], ["/stage/hero_prop1"]])
        self.assertEqual({node.node_type for node in network.nodes}, {"reference"})
        network.nodes[1].parms["primpath1"].set.assert_called_once_with("/hero_prop1")
        network.nodes[1].parms["filepath1"].set.assert_called_once_with(self.file)

    def test_sops_get_a_usd_import_that_remembers_its_file(self):
        network = self._open("/obj/geo1", "Sop")

        self.assertEqual(self.module.import_usd(self.file, "hero"), ["/obj/geo1/hero"])
        self.assertEqual(network.nodes[0].node_type, "usdimport")
        self.assertEqual(network.nodes[0].user_data, {"flux_usd_file": self.file})

    def test_object_level_gets_a_geometry_object_around_it(self):
        self._open("/obj", "Object")

        self.assertEqual(self.module.import_usd(self.file, "hero"), ["/obj/hero", "/obj/hero/hero"])

    def test_refused_imports_say_why_and_leave_no_node(self):
        network = self._open("/mat", "Vop")
        with self.assertRaisesRegex(self.module.NativeUsdError, "/mat is none of them"):
            self.module.import_usd(self.file, "hero")
        with self.assertRaisesRegex(self.module.NativeUsdError, "does not exist"):
            self.module.import_usd("C:/nowhere/hero.usd", "hero")
        self.assertEqual(network.nodes, [])


if __name__ == "__main__":
    unittest.main()

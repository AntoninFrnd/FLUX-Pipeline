# ADR 0023 points 14-16: the team builds the sequence template. Several FLUX Shot nodes
# side by side: each finds its own branch (its lights). Houdini is faked.

from __future__ import annotations

import sys
import types
import unittest

from dcc.houdini.hda import flux_shot_switch_hda


class _Parm:
    def __init__(self, value=""):
        self.value = value

    def eval(self):
        return self.value

    def evalAsString(self):
        return str(self.value)

    def set(self, value):
        self.value = value


class _Type:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class _Node:
    def __init__(self, hou, path, kind, **parms):
        self.hou, self._path, self._type = hou, path, _Type(kind)
        self.parms = {k: _Parm(v) for k, v in parms.items()}
        self._inputs: list[_Node] = []
        hou.nodes[path] = self

    def path(self):
        return self._path

    def type(self):
        return self._type

    def parm(self, name):
        return self.parms.setdefault(name, _Parm())

    def evalParm(self, name):
        return self.parm(name).eval()

    def setInput(self, _i, node):
        self._inputs = [node]

    def setInputs(self, nodes):
        self._inputs = list(nodes)

    def inputs(self):
        return self._inputs

    def outputs(self):
        return [n for n in self.hou.nodes.values() if self in n._inputs]


def _fake_hou():
    hou = types.SimpleNamespace(nodes={})
    hou.node = lambda path: hou.nodes.get(path)
    return hou


class ShotSceneBricks(unittest.TestCase):
    def setUp(self) -> None:
        self.hou = hou = _fake_hou()
        common = _Node(hou, "/stage/COMMON_LIGHTS", "light")
        self.shots = {}
        for shot in ("SH010", "SH020"):
            node = _Node(hou, f"/stage/{shot}", "flux_shot", project="P", seq="SEQ001", shot=shot)
            node.setInput(0, common)
            lights = _Node(hou, f"/stage/{shot}_LIGHTS", "light")
            lights.setInput(0, node)
            self.shots[shot] = (node, lights)
        merge = _Node(hou, "/stage/ALL", "merge")       # a sequence-level merge must not be a branch end
        merge.setInputs([self.shots["SH010"][1], self.shots["SH020"][1]])
        sys.modules["hou"] = hou
        self.addCleanup(sys.modules.pop, "hou", None)
        self.ns: dict = {}
        exec(flux_shot_switch_hda.MODULE_FUNCTIONS, self.ns)

    def test_each_shot_finds_its_own_branch(self) -> None:
        for shot, (node, lights) in self.shots.items():
            self.assertIs(self.ns["_branch_end"](node), lights, shot)

    def test_the_build_script_compiles(self) -> None:
        compile(flux_shot_switch_hda._build_code("x.hda"), "build", "exec")
        compile(flux_shot_switch_hda.BOOTSTRAP, "boot", "exec")


if __name__ == "__main__":
    unittest.main()

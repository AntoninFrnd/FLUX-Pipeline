# FLUX Render Submit HDA (Tractor farm, ADR 0015): build code, module and route, without Houdini.
from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from dcc.houdini.hda import flux_render_submit_hda as hda


class RenderSubmitHdaTests(unittest.TestCase):
    def test_code_compiles(self) -> None:
        compile(hda._build_code("x.hda"), "build", "exec")
        compile(hda.MODULE_FUNCTIONS, "module", "exec")

    def test_parms_and_icon(self) -> None:
        code = hda._build_code("x.hda")
        for token in ('"shot_node"', '"source"', '"renderer"', '"freeze"', '"btn_submit"',
                      '"status_msg"', "min_num_inputs=1", '"IconSVG"'):
            self.assertIn(token, code)
        self.assertNotIn("IconImage", code)

    def test_module_calls_backend_route_only(self) -> None:
        mod = hda.MODULE_FUNCTIONS
        for fn in ("def submit", "def sync_shot", "def _write_input_stage", '"/render/submit"'):
            self.assertIn(fn, mod)
        self.assertNotIn("tractor", mod.lower().replace("tractor de flux", ""))

    def test_shelf_build(self) -> None:
        from features.shelf_manager import api as shelf_api

        self.assertIn("flux_render_submit", {b[3] for b in shelf_api.HDA_BUILDS})


class _Parm:
    def __init__(self, value: str = "") -> None:
        self.value = value

    def evalAsString(self) -> str:
        return self.value

    def set(self, value: str) -> None:
        self.value = value

    def pressButton(self) -> None:
        pass


class _Node:
    """A node of the stage network: the FLUX Shot, the submit node, or the USD ROP it creates."""

    def __init__(self, inputs: tuple = (), **parms: str) -> None:
        self.parms = {name: _Parm(value) for name, value in parms.items()}
        self.inputs = lambda: inputs
        self.rop: _Node | None = None

    def parm(self, name: str) -> _Parm | None:
        return self.parms.get(name)

    def evalParm(self, name: str) -> int:
        return 1

    def path(self) -> str:
        return "/stage/node"

    def parent(self) -> _Node:
        return self

    def createNode(self, node_type: str, name: str) -> _Node:
        self.rop = _Node(loppath="", lopoutput="", execute="")
        return self.rop

    def errors(self) -> tuple:
        return ()

    def destroy(self) -> None:
        pass


class WriteInputStage(unittest.TestCase):
    """The stage is written in the project of the scene, and only when FLUX can take it."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self._project("demo")
        self.variables = {"$JOB": self.project, "$FLUX": f"{self.root.as_posix()}/drive"}
        self.posted: list[dict] = []

    def _project(self, name: str) -> str:
        (self.root / name / "_flux_setup").mkdir(parents=True)
        return (self.root / name).as_posix()

    def _submit(self, *, online: bool = True, shot_file: str = "") -> _Node:
        shot = _Node(resolved_path=shot_file)
        node = _Node((shot,), project="demo", seq="sq010", shot="sh0010", source="input", status_msg="",
                     shot_node="/stage/shot")
        hou = types.SimpleNamespace(
            node=lambda path: shot,
            getenv=lambda name: self.variables.get(f"${name}"),
            hipFile=types.SimpleNamespace(path=lambda: f"{self.root.as_posix()}/loose.hip"),
            text=types.SimpleNamespace(expandString=self._expand),
        )
        module: dict = {}
        with mock.patch.dict(sys.modules, {"hou": hou}):
            exec(hda.MODULE_FUNCTIONS, module)
            module["_get"] = lambda path, **kw: {} if online else {"ok": False, "error": "closed", "_offline": True}
            module["_post"] = lambda path, body, **kw: self.posted.append(body) or {"jid": 1, "title": "t"}
            module["submit"](node)
        return node

    def _expand(self, text: str) -> str:
        for name, value in self.variables.items():
            text = text.replace(name, value)
        return text

    def _assert_nothing_written(self, node: _Node, reason: str) -> None:
        self.assertIsNone(node.rop)
        self.assertEqual(self.posted, [])
        self.assertEqual([p for p in self.root.rglob("*") if p.name in ("drive", "render", "shots")], [])
        self.assertIn(reason, node.parms["status_msg"].value)

    def test_the_stage_goes_in_the_folder_of_the_assembled_shot(self) -> None:
        folder = f"{self.project}/shots/e01/sq010/sh0010"
        self._submit(shot_file=f"{folder}/usd/shot_sq010_sh0010.usda")
        written = self.posted[0]["usd_path"].replace("\\", "/")
        self.assertTrue(written.startswith(f"{folder}/render/_stages/"), written)

    def test_the_folder_is_in_the_project_of_the_scene(self) -> None:
        node = self._submit()
        self.assertTrue(self.posted[0]["usd_path"].replace("\\", "/").startswith(f"{self.project}/"), self.posted)
        self.assertEqual(Path(node.rop.parms["lopoutput"].value), Path(self.posted[0]["usd_path"]))

    def test_the_project_of_the_shot_wins_over_the_scene(self) -> None:
        self.variables["$JOB"] = self._project("other")
        self._submit(shot_file=f"{self.project}/shots/a.usd")
        self.assertTrue(self.posted[0]["usd_path"].replace("\\", "/").startswith(f"{self.project}/"), self.posted)

    def test_nothing_is_written_when_flux_is_closed(self) -> None:
        self._assert_nothing_written(self._submit(online=False), "FLUX")

    def test_nothing_is_written_outside_the_project_of_the_shot(self) -> None:
        self.variables["$JOB"] = self._project("other")
        self._assert_nothing_written(self._submit(), "demo")


if __name__ == "__main__":
    unittest.main()

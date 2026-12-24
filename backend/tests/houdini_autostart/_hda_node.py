"""A node of Houdini and the project it reads, for the tests of the code the HDAs carry."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path


class Parm:
    def __init__(self, value: object = "") -> None:
        self.value = value

    def eval(self) -> object:
        return self.value

    def evalAsString(self) -> str:  # noqa: N802 - Houdini API name
        return str(self.value)

    def unexpandedString(self) -> str:  # noqa: N802 - Houdini API name
        return str(self.value)

    def set(self, value: object) -> None:
        self.value = value


class _ParmTuple:
    def __init__(self, node: Node, name: str) -> None:
        self.node = node
        self.name = name

    def set(self, values: tuple[object, object]) -> None:
        self.node.parm(self.name + "x").set(values[0])
        self.node.parm(self.name + "y").set(values[1])


class Node:
    """Every parameter exists, no inner node does."""

    def __init__(self, **values: object) -> None:
        self.parms = {name: Parm(value) for name, value in values.items()}

    def parm(self, name: str) -> Parm:
        return self.parms.setdefault(name, Parm())

    def parmTuple(self, name: str) -> _ParmTuple:  # noqa: N802 - Houdini API name
        return _ParmTuple(self, name)

    def evalParm(self, name: str) -> object:  # noqa: N802 - Houdini API name
        return self.parm(name).eval()

    def node(self, _name: str) -> None:
        return None

    def values(self, *names: str) -> tuple[object, ...]:
        return tuple(self.evalParm(name) for name in names)


class NodeTestCase(unittest.TestCase):
    """A folder of projects with one project, "proj"."""

    def setUp(self) -> None:
        self.projects = Path(tempfile.mkdtemp(prefix="flux_hda_"))
        self.addCleanup(shutil.rmtree, self.projects, True)
        self.project = self.projects / "proj"
        self.project.mkdir()

    def file(self, relative: str, text: str = "#usda 1.0\n") -> str:
        path = self.project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path.as_posix()

    def module(self, code: str) -> dict:
        """The code of an HDA, run with the projects of the test instead of those of Houdini."""
        served: dict = {}
        exec(code, served)
        served["_scene_project"] = lambda: ""
        served["_projects_folder"] = lambda: self.projects
        served["flux_scene_path"] = lambda path: path           # $JOB: test_project_root
        served["_flux_full_path"] = lambda path: path
        return served

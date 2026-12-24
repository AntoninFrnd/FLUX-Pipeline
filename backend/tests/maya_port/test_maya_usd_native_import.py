# Native USD import of Maya: maya.cmds and pxr are faked. The tests check the stage node created, a second instance,
# and that a refused or failed import leaves the scene as it was. The real import runs in mayapy.

from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from dcc.maya import maya_usd_native_export as usd_export
from dcc.maya import maya_usd_native_import as usd_import


class FakeCmds:
    def __init__(self) -> None:
        self.nodes: list[str] = []
        self.values: dict[str, str] = {}
        self.fail_connection = False

    def about(self, version: bool = False) -> str:
        return "2026"

    def loadPlugin(self, name: str, quiet: bool = False) -> None:
        pass

    def objExists(self, node: str) -> bool:
        return node in self.nodes

    def createNode(self, kind: str, name: str, parent: str = "", skipSelect: bool = False) -> str:  # noqa: N803
        path = f"{parent}|{name}"
        number = 0
        while path in self.nodes:
            number += 1
            path = f"{parent}|{name}{number}"
        self.nodes.append(path)
        return path

    def ls(self, items: str | list[str], uuid: bool = False, long: bool = False) -> list[str]:
        return [items] if isinstance(items, str) else list(items)

    def setAttr(self, plug: str, value: str, type: str = "") -> None:
        self.values[plug] = value

    def connectAttr(self, source: str, destination: str) -> None:
        if self.fail_connection:
            raise RuntimeError("no time1")

    def delete(self, nodes: list[str]) -> None:
        self.nodes = [node for node in self.nodes if node not in nodes]


class TfError(Exception):
    pass


def open_layer(path: str) -> object:
    if Path(path).read_text() != "#usda 1.0":
        raise TfError("cannot parse")
    return object()


class MayaUsdNativeImport(unittest.TestCase):
    def setUp(self) -> None:
        self.cmds = FakeCmds()
        pxr = types.SimpleNamespace(
            Sdf=types.SimpleNamespace(Layer=types.SimpleNamespace(FindOrOpen=open_layer)),
            Tf=types.SimpleNamespace(ErrorException=TfError),
        )
        for patcher in (
            mock.patch.object(usd_import, "cmds", self.cmds),
            mock.patch.object(usd_export, "cmds", self.cmds),
            mock.patch.dict(sys.modules, {"pxr": pxr}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.write("hero.usda", "#usda 1.0")

    def write(self, name: str, text: str) -> str:
        path = self.folder / name
        path.write_text(text)
        return path.as_posix()

    def test_two_imports_give_two_instances_under_one_group(self) -> None:
        first = usd_import.import_usd(self.file, "hero")
        second = usd_import.import_usd(self.file, "hero")
        self.assertEqual(first, ["|flux_usd", "|flux_usd|hero", "|flux_usd|hero|heroShape"])
        self.assertEqual(second, ["|flux_usd|hero1", "|flux_usd|hero1|heroShape"])
        self.assertEqual(self.cmds.values["|flux_usd|hero|heroShape.filePath"], self.file)

    def test_name_becomes_a_node_name(self) -> None:
        self.assertEqual(usd_import.import_usd(self.file, "01 hero")[1], "|flux_usd|usd_01_hero")

    def test_missing_or_broken_file_creates_nothing(self) -> None:
        files: list[tuple[Any, str]] = [
            ((self.folder / "none.usd").as_posix(), "does not exist"),
            (self.write("broken.usda", "junk"), "not a readable USD"),
        ]
        for file, reason in files:
            with self.assertRaisesRegex(usd_export.NativeUsdError, reason):
                usd_import.import_usd(file, "hero")
        self.assertEqual(self.cmds.nodes, [])

    def test_failed_import_removes_what_it_created(self) -> None:
        self.cmds.fail_connection = True
        with self.assertRaisesRegex(usd_export.NativeUsdError, "no time1"):
            usd_import.import_usd(self.file, "hero")
        self.assertEqual(self.cmds.nodes, [])


if __name__ == "__main__":
    unittest.main()

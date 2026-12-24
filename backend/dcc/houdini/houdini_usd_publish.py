"""Export the department that FLUX publishes from the open Houdini scene, and tell which USD files the scene had loaded.

FLUX asks in a JSON file and reads the answer in another one, as with Maya.
"""

# hou and pxr ship no type stubs.
# pyright: reportMissingImports=false, reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false, reportAttributeAccessIssue=false
# pyright: reportUnknownParameterType=false

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import hou
from pxr import Sdf, Usd

from dcc.houdini.houdini_usd_native_export import NativeUsdError, export_department

# hou ships no type stubs.
_Node = Any
_Category = Any


def answer_export(request: str, answer: str) -> None:
    """Do the export written in the file *request*, then write in the file *answer* what came out, or why it failed."""
    asked = json.loads(Path(request).read_text(encoding="utf-8"))
    nodes = asked["nodes"] or [node.path() for node in hou.selectedNodes()]
    try:
        export = export_department(
            asked["department"], nodes, asked["file"], asked["frame_range"], asked["meters_per_unit"]
        )
        reply = {"warnings": export.warnings, "loaded": _loaded_files()}
    except NativeUsdError as exc:
        reply = {"error": str(exc)}
    Path(answer).write_text(json.dumps(reply), encoding="utf-8")


def _loaded_files() -> list[str]:
    """Every USD file that the imports of the scene read. A layer keeps its version when live moves after the import."""
    # Before opening anything: a file read now would answer with today's version.
    loaded = {layer.realPath for layer in Sdf.Layer.GetLoadedLayers()}
    files: set[str] = set()
    for stage in _imported_stages():
        for layer in stage.GetUsedLayers():
            files.add(layer.realPath)
    return sorted(files & loaded - {""})


def _imported_stages() -> Iterator[Usd.Stage]:
    for node in _nodes_of_type(hou.lopNodeTypeCategory(), "reference"):
        # None when the node cannot cook: it shows nothing to the artist either.
        stage = node.stage()
        if stage is not None:
            yield stage
    # A SOP gives no stage: the one of its file is composed again from the layers it loaded.
    for node in _nodes_of_type(hou.sopNodeTypeCategory(), "usdimport"):
        layer = Sdf.Layer.Find(node.parm("filepath1").evalAsString())
        if layer is not None:
            yield Usd.Stage.Open(layer)


def _nodes_of_type(category: _Category, name: str) -> Iterator[_Node]:
    """The nodes of every version of a type: `reference` is another type than `reference::2.0`."""
    for full_name, node_type in category.nodeTypes().items():
        if full_name.partition("::")[0] == name:
            yield from node_type.instances()

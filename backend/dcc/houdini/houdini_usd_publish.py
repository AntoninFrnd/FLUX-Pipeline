"""Export the department that FLUX publishes from the open Houdini scene, and tell which USD files the scene had loaded.

FLUX asks in a JSON file and reads the answer in another one, as with Maya.
"""

# hou and pxr ship no type stubs.
# pyright: reportMissingImports=false, reportMissingTypeStubs=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import hou
from pxr import Sdf, Usd

from dcc.houdini.houdini_usd_native_export import NativeUsdError, export_department


def answer_export(request: str, answer: str) -> None:
    """Do the export written in the file *request*, then write in the file *answer* what came out, or why it failed."""
    asked = json.loads(Path(request).read_text(encoding="utf-8"))
    nodes = asked["nodes"] or [node.path() for node in hou.selectedNodes()]
    try:
        export = export_department(asked["department"], nodes, asked["file"], asked["frame_range"])
        reply = {"warnings": export.warnings, "loaded": _loaded_files()}
    except NativeUsdError as exc:
        reply = {"error": str(exc)}
    Path(answer).write_text(json.dumps(reply), encoding="utf-8")


def _loaded_files() -> list[str]:
    """Every USD file that the imports of the scene read. A layer keeps its version when live moves after the import."""
    files: set[str] = set()
    for file in _imported_files():
        layer = Sdf.Layer.Find(file)
        # Not loaded: opening it now would answer with today's version.
        if layer is None:
            continue
        for used in Usd.Stage.Open(layer).GetUsedLayers():
            files.add(used.realPath)
    return sorted(files - {""})


def _imported_files() -> Iterator[str]:
    lops, sops = hou.lopNodeTypeCategory(), hou.sopNodeTypeCategory()
    for category, node_type in ((lops, "reference"), (sops, "usdimport")):
        for node in hou.nodeType(category, node_type).instances():
            yield node.parm("filepath1").evalAsString()

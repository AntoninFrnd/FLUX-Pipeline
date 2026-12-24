"""Export the department that FLUX publishes from the open Maya scene, and tell which USD files the scene had loaded.

FLUX asks in a JSON file and reads the answer in another one: a commandPort carries one short line each way.
"""

# maya.cmds and mayaUsd ship no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

from dcc.maya.maya_usd_native_export import NativeUsdError, export_department

try:
    import maya.cmds as cmds
except ImportError:
    cmds = cast("Any", None)

_STAGE_NODE = "mayaUsdProxyShape"


def answer_export(request: str, answer: str) -> None:
    """Do the export written in the file *request*, then write in the file *answer* what came out, or why it failed."""
    asked = json.loads(Path(request).read_text(encoding="utf-8"))
    nodes = asked["nodes"] or cmds.ls(selection=True, long=True) or []
    try:
        export = export_department(asked["department"], nodes, asked["file"], asked["frame_range"])
        reply = {"warnings": export.warnings, "loaded": _loaded_files()}
    except NativeUsdError as exc:
        reply = {"error": str(exc)}
    Path(answer).write_text(json.dumps(reply), encoding="utf-8")


def _loaded_files() -> list[str]:
    """Every USD file that the stages of the scene read. A stage keeps its version when live moves after the import."""
    shapes = cmds.ls(type=_STAGE_NODE, long=True) or []
    if not shapes:
        return []
    # Only there once the USD plugin is loaded, which such a node needs.
    import mayaUsd.lib  # noqa: PLC0415

    files: set[str] = set()
    for shape in shapes:
        stage = mayaUsd.lib.GetPrim(shape).GetStage()
        for layer in stage.GetUsedLayers():
            files.add(layer.realPath)
    return sorted(files - {""})

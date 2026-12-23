"""FLUX Work inside Maya: say which scene is open, and save it as a version.

Runs in Maya, called by the hub through the commandPort (dcc.maya.import_prep.call_maya_update); each function
writes its answer as JSON in *result_path*, the commandPort returning nothing reliable.
"""

# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

try:
    import maya.cmds as cmds
except ImportError:
    cmds = cast("Any", None)


def scene_state(result_path: str) -> None:
    """The open scene and the format it is saved in: a .mb stays a .mb, everything else is a .ma."""
    path = cmds.file(query=True, sceneName=True) or ""
    ext = ".mb" if path.lower().endswith(".mb") else ".ma"
    _answer(result_path, {"ok": True, "path": path, "ext": ext, "software_version": cmds.about(version=True)})


def save_scene_as(path: str, result_path: str) -> None:
    """Save the open scene to *path*. When Maya refuses, the scene takes its former name back."""
    former = cmds.file(query=True, sceneName=True) or ""
    scene_type = "mayaBinary" if path.lower().endswith(".mb") else "mayaAscii"
    try:
        cmds.file(rename=path)
        cmds.file(save=True, type=scene_type)
    except RuntimeError as exc:
        cmds.file(rename=former or "untitled")
        _answer(result_path, {"ok": False, "error": str(exc).strip()})
        return
    _answer(result_path, {"ok": True})


def _answer(result_path: str, data: dict[str, Any]) -> None:
    Path(result_path).write_text(json.dumps(data), encoding="utf-8")

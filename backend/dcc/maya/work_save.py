"""FLUX Work inside Maya: say which scene is open, save it as a version, open one or start a new one.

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
    answer = {"ok": True, "path": path, "ext": ext, "software_version": cmds.about(version=True)}
    _answer(result_path, {**answer, "modified": _has_work_to_lose(path)})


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


def open_scene(path: str, result_path: str) -> None:
    """Open *path* in place of the current scene. A missing reference or plugin makes Maya raise on a scene that is
    open all the same, so the name of the scene tells whether it worked."""
    error = ""
    try:
        cmds.file(path, open=True, force=True, ignoreVersion=True, prompt=False)
    except RuntimeError as exc:
        error = str(exc).strip()
    opened = cmds.file(query=True, sceneName=True) or ""
    if Path(opened) != Path(path):
        _answer(result_path, {"ok": False, "error": error or "Maya n'a pas ouvert la scene"})
        return
    _answer(result_path, {"ok": True})


def new_scene(fps: str, first: str, last: str, result_path: str) -> None:
    """A new scene at the frame rate of the project, on the range of the shot when *first* is given."""
    try:
        cmds.file(new=True, force=True)
        cmds.currentUnit(time=f"{float(fps):g}fps")
        if first:
            cmds.playbackOptions(minTime=int(first), animationStartTime=int(first))
            cmds.playbackOptions(maxTime=int(last), animationEndTime=int(last))
            cmds.currentTime(int(first))
    except RuntimeError as exc:
        _answer(result_path, {"ok": False, "error": str(exc).strip()})
        return
    _answer(result_path, {"ok": True})


def _has_work_to_lose(path: str) -> bool:
    """Maya calls a scene modified as soon as its frame range is set, so a new scene counts only with objects in it."""
    if not cmds.file(query=True, modified=True):
        return False
    own_objects = set(cmds.ls(assemblies=True)) - {"persp", "top", "front", "side"}
    return bool(path or own_objects)


def _answer(result_path: str, data: dict[str, Any]) -> None:
    Path(result_path).write_text(json.dumps(data), encoding="utf-8")

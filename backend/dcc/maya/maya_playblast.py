"""Playblast of the active viewport (Flows node mayPlayblast, P6a).

Runs INSIDE Maya (imported from the backend root like maya_update / maya_keys, through
the session of the flow). A playblast needs a visible viewport: Live session only
(E_LIVE_ONLY in headless). Python 3.10 (Maya 2024), maya.cmds only.
NOT validated in Maya by a test: to check live (P6a "Verification live par le mainteneur" 3).

Formats: "sequence" = PNG images <out>.####.png ; "mov" / "mp4" = Maya's "qt" movie with
H.264 (needs the H.264 codec of the Maya build; the error says so when it is missing).
"""

# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import json
import os
from types import ModuleType


def playblast(
    out_path: str,
    start: float | str | None = None,
    end: float | str | None = None,
    width: int = 0,
    height: int = 0,
    fmt: str = "mov",
    camera: str = "",
    overwrite: bool = False,
) -> str:
    """Capture the active viewport; returns the written file (or the first image)."""
    import maya.cmds as cmds  # noqa: PLC0415 - only inside Maya

    panel = _active_panel(cmds)
    if camera:
        if not cmds.objExists(camera):
            raise RuntimeError(f"camera introuvable : {camera}")
        cmds.lookThru(panel, camera)
    start = cmds.playbackOptions(q=True, minTime=True) if start in (None, "") else float(start)
    end = cmds.playbackOptions(q=True, maxTime=True) if end in (None, "") else float(end)
    base = os.path.splitext(out_path)[0]
    if fmt == "sequence":
        kwargs = {"format": "image", "compression": "png"}
        target = base
        first = f"{base}.{int(start):04d}.png"
    else:
        kwargs = {"format": "qt", "compression": "H.264"}
        target = base + ("." + fmt)
        first = target
    if os.path.exists(first) and not overwrite:
        raise RuntimeError(f"{first} existe deja : coche overwrite")
    folder = os.path.dirname(target)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    size = {"widthHeight": (int(width), int(height))} if width and height else {"percent": 100}
    written = cmds.playblast(
        filename=target,
        startTime=start,
        endTime=end,
        viewer=False,
        showOrnaments=False,
        forceOverwrite=bool(overwrite),
        offScreen=True,
        clearCache=True,
        quality=100,
        editorPanelName=panel,
        **kwargs,
        **size,
    )
    if fmt == "sequence":
        return first
    return written or target


def run_playblast(config_json: str, result_path: str) -> None:
    """Session entry: config = {out, start, end, width, height, fmt, camera, overwrite}."""
    try:
        cfg = json.loads(config_json)
        out = {
            "ok": True,
            "file": playblast(
                cfg["out"],
                cfg.get("start"),
                cfg.get("end"),
                cfg.get("width") or 0,
                cfg.get("height") or 0,
                cfg.get("fmt") or "mov",
                cfg.get("camera") or "",
                bool(cfg.get("overwrite")),
            ),
        }
    except Exception as exc:  # noqa: BLE001 - reported to the flow
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    with open(result_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh)


def _active_panel(cmds: ModuleType) -> str:
    panel = cmds.getPanel(withFocus=True)
    if not panel or cmds.getPanel(typeOf=panel) != "modelPanel":
        visible = [p for p in (cmds.getPanel(visiblePanels=True) or []) if cmds.getPanel(typeOf=p) == "modelPanel"]
        if not visible:
            raise RuntimeError("aucune vue 3D visible : ouvre un viewport (session Live)")
        panel = visible[0]
    return panel

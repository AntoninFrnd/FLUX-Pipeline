"""Programmatic Flux shelf creation inside Maya.
Not called at startup any more (the old flux_bridge.py was removed on 2026-09-18, see tag archive/pre-cleanup).
"""

# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

from typing import Any, cast

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path inside Maya
from core.constants import DCC_PORTS
from flux_runtime.logs import get_logger

log = get_logger(__name__)

try:
    import maya.cmds as cmds
    import maya.mel as mel
except ImportError:
    cmds = cast("Any", None)
    mel = cast("Any", None)

_IN_MAYA = cmds is not None

_SHELF_NAME = "Flux"

_MAYA_PORT = DCC_PORTS["Maya"]

# Build Connect command without nested quotes
_CONNECT_CMD = f"import maya.cmds as mc; mc.commandPort(name='127.0.0.1:{_MAYA_PORT}', sourceType='python')"

_BUTTONS: list[dict[str, str]] = [
    {
        "label": "Publish",
        "annotation": "Flux · Publish scene to pipeline",
        "command": "from dcc.maya import maya_publish; maya_publish.publish()",
    },
    {
        "label": "Import",
        "annotation": "Flux · Import asset from pipeline",
        "command": "from dcc.maya import maya_import; maya_import.open_importer()",
    },
    {
        "label": "Connect",
        "annotation": f"Flux · Open commandPort (port {_MAYA_PORT})",
        "command": _CONNECT_CMD,
    },
    {
        "label": "Hub",
        "annotation": "Flux · Open Flux Hub",
        "command": "from dcc.maya import maya_connection; maya_connection.open_hub()",
    },
]


def create_flux_shelf() -> bool:
    """Create the Flux shelf tab with all buttons.

    No-op and returns True if the shelf already exists.
    Returns False on failure or when not inside Maya.
    """
    if not _IN_MAYA:
        log.error("create_flux_shelf: not running inside Maya")
        return False
    if _shelf_exists():
        log.debug("Flux shelf already present — skipping creation")
        return True
    try:
        shelf_top = _get_shelf_top_level()
        cmds.shelfLayout(_SHELF_NAME, parent=shelf_top)
        for btn in _BUTTONS:
            cmds.shelfButton(
                label=btn["label"],
                annotation=btn["annotation"],
                image1="commandButton.png",
                sourceType="python",
                command=btn["command"],
                parent=_SHELF_NAME,
            )
        log.info("Flux shelf created (%d buttons)", len(_BUTTONS))
        return True
    except Exception as exc:  # noqa: BLE001 - Maya UI commands raise anything
        log.error("create_flux_shelf failed: %s", exc)
        return False


def remove_flux_shelf() -> bool:
    """Delete the Flux shelf tab from Maya. Returns True on success."""
    if not _IN_MAYA:
        log.error("remove_flux_shelf: not running inside Maya")
        return False
    if not _shelf_exists():
        return True
    try:
        cmds.deleteUI(_SHELF_NAME, layout=True)
        log.info("Flux shelf removed")
        return True
    except Exception as exc:  # noqa: BLE001 - Maya UI commands raise anything
        log.error("remove_flux_shelf failed: %s", exc)
        return False


def _get_shelf_top_level() -> str:
    return mel.eval("$_ = $gShelfTopLevel")


def _shelf_exists() -> bool:
    return bool(cmds.shelfLayout(_SHELF_NAME, exists=True))

"""Bring a published USD, or an assembled asset, into the open Maya scene.

A USD stage node reads the file: nothing is converted into Maya nodes, the composition (layers, payloads, variants)
stays, and the file is read again when the scene reopens. Every import sits under one group, so it can be found and
pointed at another file later: the path is on its shape.
"""

# maya.cmds and pxr ship no type stubs.
# pyright: reportMissingImports=false, reportMissingTypeStubs=false, reportAttributeAccessIssue=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

from dcc.maya.import_prep import ascii_path
from dcc.maya.maya_usd_native_export import NativeUsdError, require_usd

try:
    import maya.cmds as cmds
except ImportError:
    cmds = cast("Any", None)

IMPORT_GROUP = "flux_usd"
_STAGE_NODE = "mayaUsdProxyShape"


def import_usd(file: str, name: str) -> list[str]:
    """Add *file* to the scene as a new instance called *name*; returns the nodes created, as long names.

    The selection and the time do not change. Raises NativeUsdError, and then leaves the scene as it was.
    """
    require_usd()
    path = Path(file)
    _require_readable(path)
    # A stage node is empty, without a word, for a path with accents.
    stage_path = ascii_path(path)
    if stage_path is None:
        raise NativeUsdError(f"Maya cannot read a USD with accents in its path, rename: {path}")

    created: list[str] = []
    try:
        _create_stage(stage_path, _to_node_name(name), created)
        # Long names are read at the end: parenting changes them.
        return cmds.ls(created, long=True)
    except RuntimeError as exc:
        if created:
            cmds.delete(cmds.ls(created, long=True))
        raise NativeUsdError(f"the USD import of {path.name} failed: {exc}") from exc


def _require_readable(path: Path) -> None:
    """A stage node shows nothing, without a word, for a file it cannot read."""
    # Only inside Maya, which ships its own pxr.
    from pxr import Sdf, Tf  # noqa: PLC0415

    if not path.is_file():
        raise NativeUsdError(f"the file does not exist: {path}")
    try:
        layer = Sdf.Layer.FindOrOpen(path.as_posix())
    except Tf.ErrorException as exc:
        raise NativeUsdError(f"not a readable USD: {path.name}: {exc}") from exc
    if layer is None:
        raise NativeUsdError(f"not a readable USD: {path.name}")


def _to_node_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name)
    return cleaned if cleaned[:1].isalpha() else f"usd_{cleaned}"


def _create_stage(path: str, name: str, created: list[str]) -> None:
    """Fill *created* with the UUID of each new node, as they appear."""
    group = f"|{IMPORT_GROUP}"
    if not cmds.objExists(group):
        group = cmds.createNode("transform", name=IMPORT_GROUP, skipSelect=True)
        created.extend(cmds.ls(group, uuid=True))

    transform = cmds.createNode("transform", name=name, parent=group, skipSelect=True)
    created.extend(cmds.ls(transform, uuid=True))

    shape = cmds.createNode(_STAGE_NODE, name=f"{name}Shape", parent=transform, skipSelect=True)
    created.extend(cmds.ls(shape, uuid=True))

    cmds.setAttr(f"{shape}.filePath", path, type="string")
    # Without it the stage stays on one frame.
    cmds.connectAttr("time1.outTime", f"{shape}.time")

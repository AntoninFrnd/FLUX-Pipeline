"""Bring a published USD into the scene open in Houdini, as a live reference to its file.

One native node is added to the network the artist is looking at: a Reference LOP or a USD Import SOP. Nothing is
opened, replaced or rewired. Each call adds a new node, so the same file can be there several times.
"""

# hou ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path
from typing import Any

import hou

from dcc.houdini.houdini_usd_native_export import NativeUsdError
from dcc.houdini.project_root import PROJECT_ROOT_CODE

# hou ships no type stubs.
_Node = Any

# Kept on the node, to find and update what was imported.
_FILE_KEY = "flux_usd_file"


def import_usd(file: str, name: str) -> list[str]:
    """Add *file* to the open LOP, SOP or object network under *name*; returns the paths of the nodes created.

    Raises NativeUsdError.
    """
    source = Path(file)
    if not source.is_file():
        raise NativeUsdError(f"the file does not exist: {file}")

    network = _open_network()
    node_name = hou.text.variableName(name)
    stored = _scene_path(source.as_posix())
    created: list[_Node] = []
    try:
        with hou.undos.group("Import USD"):
            category = network.childTypeCategory()
            if category == hou.lopNodeTypeCategory():
                _add_reference(network, stored, node_name, created)
            elif category == hou.sopNodeTypeCategory():
                _add_usd_import(network, stored, node_name, created)
            elif category == hou.objNodeTypeCategory():
                container = network.createNode("geo", node_name)
                created.append(container)
                _add_usd_import(container, stored, node_name, created)
            else:
                raise NativeUsdError(f"open a LOP, SOP or object network to import: {network.path()} is none of them")

            created[0].moveToGoodPosition()
    except hou.Error as exc:
        if created:
            created[0].destroy()
        raise NativeUsdError(f"Houdini could not import {file}: {exc.instanceMessage()}") from exc

    return [node.path() for node in created]


def _scene_path(file: str) -> str:
    """*file* as the scene keeps it: "$JOB/..." inside the project, so it opens without FLUX."""
    project_root: dict[str, Any] = {}
    exec(PROJECT_ROOT_CODE, project_root)  # noqa: S102 - the code the HDAs embed
    return project_root["flux_scene_path"](file)


def _open_network() -> _Node:
    if hou.isUIAvailable():
        editor = hou.ui.paneTabOfType(hou.paneTabType.NetworkEditor)
        if editor is not None:
            return editor.pwd()
    return hou.pwd()


def _add_reference(network: _Node, file: str, node_name: str, created: list[_Node]) -> None:
    node = network.createNode("reference", node_name)
    created.append(node)
    # The node name is unique, so two imports never share a prim.
    node.parm("primpath1").set(f"/{node.name()}")
    node.parm("filepath1").set(file)
    node.setUserData(_FILE_KEY, file)


def _add_usd_import(network: _Node, file: str, node_name: str, created: list[_Node]) -> None:
    node = network.createNode("usdimport", node_name)
    created.append(node)
    node.parm("filepath1").set(file)
    # The default brings the proxy geometry instead of the render one.
    node.parm("purpose").set("render")
    node.setUserData(_FILE_KEY, file)

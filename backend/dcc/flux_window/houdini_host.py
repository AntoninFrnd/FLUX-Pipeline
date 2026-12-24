"""Open the FLUX window in Houdini."""

# hou ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import sys

import hou

from dcc.flux_window.qt import QtObject
from dcc.flux_window.window import show_window


def open_window() -> None:
    """Show the FLUX window on the task of the open scene."""
    show_window(HoudiniHost())


class HoudiniHost:
    """This Houdini."""

    software = "houdini"
    formats = ("usd", "bgeo.sc", "abc", "fbx", "obj")

    def scene_file(self) -> str:
        """The open scene."""
        return hou.hipFile.path()

    def frame_range(self) -> tuple[int, int]:
        """The playbar range."""
        first, last = hou.playbar.frameRange()
        return int(first), int(last)

    def selection(self) -> list[str]:
        """Path of the selected node: an export writes one."""
        return [node.path() for node in hou.selectedNodes()[:1]]

    def port(self) -> int | None:
        """The port of the FLUX server of this Houdini."""
        server = sys.modules.get("flux_houdini_server")
        return None if server is None else server._httpd.server_address[1]

    def usd_nodes(self) -> list[str]:
        """The selected node, or the geometry of the selected object."""
        nodes: list[str] = []
        for node in hou.selectedNodes()[:1]:
            is_object = node.type().category() == hou.objNodeTypeCategory()
            shown = node.renderNode() if is_object else node
            nodes.append((shown or node).path())
        return nodes

    def main_window(self) -> QtObject:
        """The Houdini window."""
        return hou.qt.mainWindow()

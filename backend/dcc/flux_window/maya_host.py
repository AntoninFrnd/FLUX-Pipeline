"""Open the FLUX window in Maya."""

# maya.cmds ships no type stubs.
# pyright: reportMissingImports=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

from __future__ import annotations

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
import maya.cmds as cmds
from core.constants import DCC_PORT_RANGES

from dcc.flux_window.qt import QtObject, QtWidgets
from dcc.flux_window.window import show_window

_FIRST_USD_VERSION = 2026


def open_window() -> None:
    """Show the FLUX window on the task of the open scene."""
    show_window(MayaHost())


class MayaHost:
    """This Maya."""

    software = "maya"

    @property
    def formats(self) -> tuple[str, ...]:
        """USD only where Maya writes it natively."""
        classic = ("ma", "abc", "fbx", "obj")
        return ("usd", *classic) if int(cmds.about(majorVersion=True)) >= _FIRST_USD_VERSION else classic

    def scene_file(self) -> str:
        """The open scene."""
        return cmds.file(query=True, sceneName=True) or ""

    def frame_range(self) -> tuple[int, int]:
        """The playback range."""
        first = cmds.playbackOptions(query=True, minTime=True)
        last = cmds.playbackOptions(query=True, maxTime=True)
        return int(first), int(last)

    def selection(self) -> list[str]:
        """Names of the selected objects."""
        return cmds.ls(selection=True) or []

    def port(self) -> int | None:
        """The commandPort of this Maya."""
        first, count = DCC_PORT_RANGES["Maya"]
        for port in range(first, first + count):
            # Maya may raise instead of answering False.
            try:
                is_open = cmds.commandPort(f"127.0.0.1:{port}", query=True)
            except RuntimeError:
                continue
            if is_open:
                return port
        return None

    def usd_nodes(self) -> list[str]:
        """FLUX reads the selection of Maya itself."""
        return []

    def main_window(self) -> QtObject:
        """The Maya window."""
        for widget in QtWidgets.QApplication.topLevelWidgets():
            if widget.objectName() == "MayaWindow":
                return widget
        return None

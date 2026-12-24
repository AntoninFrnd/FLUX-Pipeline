"""What the FLUX window needs of the program it opens in."""

from __future__ import annotations

from typing import Protocol

from dcc.flux_window.qt import QtObject


class Host(Protocol):
    """Maya or Houdini, as the window sees it."""

    @property
    def software(self) -> str:
        """The name in the routes of FLUX: "maya" or "houdini"."""
        ...

    @property
    def formats(self) -> tuple[str, ...]:
        """The formats it exports, the most used first."""
        ...

    def scene_file(self) -> str:
        """The open scene, "" when it was never saved."""
        ...

    def frame_range(self) -> tuple[int, int]:
        """First and last frame of the playback."""
        ...

    def selection(self) -> list[str]:
        """What is selected, which is what an export writes."""
        ...

    def port(self) -> int | None:
        """Where FLUX reaches this program, None when its bridge is closed: several can be open."""
        ...

    def usd_nodes(self) -> list[str]:
        """The nodes FLUX reads for a USD publish; empty lets it read the selection."""
        ...

    def main_window(self) -> QtObject:
        """The Qt window the FLUX window stays above."""
        ...

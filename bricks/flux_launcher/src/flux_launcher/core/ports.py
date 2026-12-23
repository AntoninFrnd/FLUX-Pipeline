"""What the launcher asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in its user settings (exe paths chosen by hand), its startup scripts and frame
range, and the Unreal host project; the brick's own command line runs with none of them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# Starts *arguments* detached with *environment*; raises OSError or UnsafeArgumentError when it cannot.
StartProcess = Callable[[list[str], dict[str, str]], None]

# The scene a DCC opens when launched without one (Unreal: the FLUX host project), or None.
DefaultScene = Callable[[str, str], str | None]


class CustomPaths(Protocol):
    """Exe paths the user chose by hand, by launcher key."""

    def get(self, launcher_key: str) -> str | None:
        """The chosen exe of *launcher_key*, or None."""
        ...

    def set(self, launcher_key: str, path: str) -> None:
        """Remember *path* as the exe of *launcher_key*."""
        ...


class NoCustomPaths:
    """A pipe where nobody chose an exe by hand: detection alone, nothing remembered."""

    def get(self, launcher_key: str) -> str | None:
        """Never a chosen path."""
        return None

    def set(self, launcher_key: str, path: str) -> None:
        """Nothing to remember into."""


def no_default_scene(launcher_key: str, exe: str) -> str | None:
    """A DCC launched without a scene opens nothing."""
    return None


@dataclass(frozen=True)
class EmptySceneStart:
    """How an empty Maya or Houdini session starts on the pipe's frame range and frame rate.

    *scripts*: {launcher key: command-line arguments running its startup script; the last one is the script
    file}. A missing script is skipped (the DCC starts normally). The range goes to the DCC through
    FLUX_FRAME_START and FLUX_FRAME_END, the frame rate through FLUX_FPS. Without *fps* the DCC keeps its own.
    """

    scripts: Mapping[str, tuple[str, ...]]
    frame_start: int
    frame_end: int
    fps: float | None = None


NO_EMPTY_SCENE_START = EmptySceneStart(scripts={}, frame_start=0, frame_end=0)


def startup_scripts(folder: Path) -> dict[str, tuple[str, ...]]:
    """The frame-range startup scripts shipped in *folder*, as EmptySceneStart.scripts."""
    return {
        "maya": ("-script", str(folder / "flux_frame_range.mel")),
        "houdini": (str(folder / "flux_frame_range.cmd"),),
    }

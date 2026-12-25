"""Show a USD file of a project in 3D, without opening Maya nor Houdini.

The window is the usdview that ships with Houdini, run by `resources/usdview/scene_view.py`. It takes seconds to build
and a fraction of one to change scene: one is kept out of sight, ready for the next file.
"""

from __future__ import annotations

import os
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from features.launcher import api as launcher

USD_SUFFIXES = frozenset({".usd", ".usda", ".usdc", ".usdz"})
_COMPILED = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "FLUX" / "usdview"
_SCRIPT = Path(__file__).resolve().parents[2] / "resources" / "usdview" / "scene_view.py"


class NoViewerError(Exception):
    """No Houdini with usdview on this machine."""


@dataclass
class _Viewer:
    houdini: Path
    process: subprocess.Popen[str]

    def runs(self, houdini: Path) -> bool:
        return self.houdini == houdini and self.process.poll() is None

    def leave(self) -> None:
        """Let it end by itself, once its window is closed."""
        if self.process.stdin:
            self.process.stdin.close()


_viewer: _Viewer | None = None
_one_at_a_time = threading.Lock()


def prepare_scene_view() -> None:
    """Build the window out of sight, so that the next file shows at once.

    Raises NoViewerError, OSError, and VersionNotInstalledError when the Houdini of the project is not installed.
    """
    with _one_at_a_time:
        _ready_viewer()


def open_scene_view(file: Path) -> None:
    """Show *file* in the 3D window. Raises as `prepare_scene_view`."""
    with _one_at_a_time:
        orders = _ready_viewer().process.stdin
        if orders:
            orders.write(f"{file}\n")
            orders.flush()


def _ready_viewer() -> _Viewer:
    global _viewer
    houdini = _houdini_folder()
    if _viewer and _viewer.runs(houdini):
        return _viewer
    if _viewer:
        _viewer.leave()
    _viewer = _Viewer(houdini, _start(houdini))
    return _viewer


def _houdini_folder() -> Path:
    hython = launcher.find_next_to("houdini", "hython.exe")
    if hython is None:
        raise NoViewerError("La vue 3D utilise Houdini, qui n'est pas installé sur cette machine")
    return hython.parent.parent


def _start(houdini: Path) -> subprocess.Popen[str]:
    python = _python_with_usdview(houdini)
    return subprocess.Popen(
        [str(python / "python.exe"), str(_SCRIPT)],
        env=launcher.clean_environment() | _houdini_environment(houdini, python),
        # A console program: without the flag a black window would stay behind the image.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )


def _python_with_usdview(houdini: Path) -> Path:
    # Not hython: it takes two seconds more to start, and a licence of Houdini.
    for viewer in sorted(houdini.glob("python3*/lib/site-packages/pxr/Usdviewq"), reverse=True):
        python = viewer.parents[3]
        if (python / "python.exe").is_file():
            return python
    raise NoViewerError(f"{houdini.name} est installé sans usdview, que la vue 3D utilise")


def _houdini_environment(houdini: Path, python: Path) -> dict[str, str]:
    """What hython would set for usdview: the libraries, Qt, and the USD plugins that draw MaterialX."""
    return {
        "HFS": str(houdini),
        "HB": str(houdini / "bin"),
        "HH": str(houdini / "houdini"),
        "PATH": f"{houdini / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "PXR_PLUGINPATH_NAME": str(houdini / "houdini" / "dso" / "usd_plugins"),
        "PYTHONPATH": str(python / "lib" / "site-packages-forced"),
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        # The folder of Houdini is read-only: without this its Python compiles usdview again at each start.
        "PYTHONPYCACHEPREFIX": str(_COMPILED),
    }

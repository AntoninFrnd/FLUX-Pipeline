"""Public door of launcher: the only module other code imports from features.launcher.

The engine is the flux_launcher brick (bricks/flux_launcher): DCC detection, detached launch with a clean
environment, bridge installs. This door plugs into it what only the FLUX backend knows: the exe paths
chosen in the user settings (core.config), the frame-range startup scripts of backend/resources/startup
with the FLUX default range, the Unreal host project (dcc.api, ADR 0052), and what the active project asks for:
its frame rate and the version of each software (project.json "fps" and "software_versions").

The detector and the launcher are built at each call, so a test that patches core.config or a name of this
door (start_detached) is followed. The function names are the ones callers used before the brick existed.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import cast

from core import config, paths
from core.constants import DEFAULT_FRAME_END, DEFAULT_FRAME_START
from flux_folders import fps_of
from flux_launcher import (
    LAUNCHER_KEYS,
    Detector,
    EmptySceneStart,
    Launcher,
    VersionNotInstalledError,
    install_all_bridges,
    start_detached,
    startup_scripts,
)
from flux_runtime.logs import get_logger
from utils import project_utils

__all__ = [
    "DCC_FRONTEND_KEYS",
    "VersionNotInstalledError",
    "clean_environment",
    "find_dcc_exe",
    "find_next_to",
    "get_installed_dccs",
    "install_all_bridges",
    "installed_versions",
    "launch_dcc",
    "launch_exe",
    "list_dcc_candidates",
    "resolve_exe",
    "set_custom_exe_path",
]

log = get_logger(__name__)

# Launcher keys the user may enable (per-user enabled_dccs validation).
DCC_FRONTEND_KEYS: frozenset[str] = LAUNCHER_KEYS

# Shipped with the backend (packaging/backend.spec bundles resources/), so nothing is installed in DCC prefs.
STARTUP_DIR = Path(__file__).resolve().parents[2] / "resources" / "startup"


class SettingsPaths:
    """The exe paths chosen in the user settings (config.json "dcc_paths")."""

    def get(self, launcher_key: str) -> str | None:
        """The chosen exe of *launcher_key*, or None."""
        return config.get_dcc_exe(launcher_key)

    def set(self, launcher_key: str, path: str) -> None:
        """Save *path* as the chosen exe of *launcher_key*."""
        config.set_dcc_exe(launcher_key, path)


def get_installed_dccs() -> dict[str, str]:
    """{launcher key: exe} of every DCC found, the exe chosen in the settings first."""
    return _detector().installed()


def list_dcc_candidates(dcc_key: str) -> list[str]:
    """Every install of *dcc_key* on this machine, best first."""
    return _detector().candidates(dcc_key)


def installed_versions() -> dict[str, list[str]]:
    """{launcher key: versions on this machine, best first} of every DCC; [] when none can be told."""
    detector = _detector()
    installed: dict[str, list[str]] = {}
    for launcher_key in sorted(LAUNCHER_KEYS):
        installed[launcher_key] = list(detector.versions(launcher_key))
    return installed


def resolve_exe(dcc_name: str) -> str | None:
    """The exe of *dcc_name* in the version of the active project, else the settings' one, else the best detected.

    VersionNotInstalledError when the version of the project is not on this machine; None when nothing is found.
    """
    version = _project_version(dcc_name)
    if version:
        return _detector().resolve_version(dcc_name, version)
    return _detector().resolve(dcc_name)


def find_dcc_exe(dcc_key: str) -> str | None:
    """The best install of *dcc_key*, saved in the settings as its chosen exe; None when nothing is found."""
    return _detector().find_and_remember(dcc_key)


def set_custom_exe_path(dcc_name: str, path: str) -> None:
    """Save *path* in the settings as the exe of *dcc_name*."""
    _detector().choose(dcc_name, path)


def find_next_to(dcc_key: str, program: str) -> Path | None:
    """*program* (hython.exe, mayapy.exe) next to *dcc_key* in the version of the active project.

    Without one, next to the exe of the settings, else the newest install that has it. VersionNotInstalledError
    when the version of the project is not on this machine: a scene is never built in another one.
    """
    return _detector().find_next_to(dcc_key, program, _project_version(dcc_key))


def clean_environment() -> dict[str, str]:
    """A copy of the environment without FLUX's Python, so a child process starts like a Start-menu launch."""
    return _launcher().clean_environment()


def launch_dcc(dcc_name: str, scene: str | None = None, version: str | None = None) -> bool:
    """Start *dcc_name* detached from FLUX, on *scene* or empty; True once started.

    Empty, it starts on the FLUX frame range and the frame rate of the active project.

    *version* is for this launch only; without it, the version the active project asks for. Neither: the exe of
    the settings, else the newest install. VersionNotInstalledError when the version is not on this machine.
    """
    return _launcher().launch_dcc(dcc_name, scene, version or _project_version(dcc_name))


def launch_exe(exe: str, scene: str | None = None, *, label: str | None = None) -> bool:
    """Start any *exe* (an extension bridge's program) detached like a DCC; True once started."""
    return _launcher().launch_exe(exe, scene, label=label)


def _detector() -> Detector:
    return Detector(SettingsPaths(), os.environ)


def _launcher() -> Launcher:
    settings = _project_settings()
    empty_scene_start = EmptySceneStart(
        startup_scripts(STARTUP_DIR),
        DEFAULT_FRAME_START,
        DEFAULT_FRAME_END,
        fps_of(settings) if settings else None,
    )
    return Launcher(_detector(), start_detached, os.environ, empty_scene_start, _unreal_host_project)


def _project_settings() -> dict[str, object]:
    """The settings of the active project, {} without a project."""
    from features.folder_manager import api as folders_door  # noqa: PLC0415  it imports this door back

    project = project_utils.get_current_project()
    if not project:
        return {}
    return folders_door.read_project_config(paths.get_project_path(project)) or {}


def _project_version(launcher_key: str) -> str | None:
    """The version of *launcher_key* chosen in the settings of the active project, None without a choice."""
    versions = _project_settings().get("software_versions")
    if not isinstance(versions, dict):
        return None
    return cast("dict[str, str]", versions).get(launcher_key)


def _unreal_host_project(launcher_key: str, exe: str) -> str | None:
    """Unreal opens the FLUX host project (its bridge plugin refreshed); other DCCs open nothing."""
    if launcher_key != "unreal":
        return None

    from dcc import api as dcc_api  # noqa: PLC0415  DCC drivers import this door back: loaded at call time

    try:
        return str(dcc_api.autostart("unreal").ensure_project(exe))
    except OSError as exc:
        log.error("Unreal host project not written (%s): launching Unreal without it", exc)
        return None

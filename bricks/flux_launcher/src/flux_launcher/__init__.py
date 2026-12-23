"""flux_launcher: find the DCCs installed on a machine and start them detached, with a clean environment.

Public names are re-exported here; the layers below are the brick's own business.
"""

from flux_launcher.core.command_line import UnsafeArgumentError
from flux_launcher.core.install_patterns import LAUNCHER_KEYS
from flux_launcher.core.ports import (
    NO_EMPTY_SCENE_START,
    CustomPaths,
    DefaultScene,
    EmptySceneStart,
    NoCustomPaths,
    StartProcess,
    no_default_scene,
    startup_scripts,
)
from flux_launcher.infrastructure.detached_process import start_detached
from flux_launcher.services.bridges import BridgeInstaller, BridgeReport, install_all_bridges
from flux_launcher.services.detection import Detector, VersionNotInstalledError
from flux_launcher.services.launching import Launcher

__all__ = [
    "LAUNCHER_KEYS",
    "NO_EMPTY_SCENE_START",
    "BridgeInstaller",
    "BridgeReport",
    "CustomPaths",
    "DefaultScene",
    "Detector",
    "EmptySceneStart",
    "Launcher",
    "NoCustomPaths",
    "StartProcess",
    "UnsafeArgumentError",
    "VersionNotInstalledError",
    "install_all_bridges",
    "no_default_scene",
    "start_detached",
    "startup_scripts",
]

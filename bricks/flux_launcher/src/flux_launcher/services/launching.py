"""Start DCCs detached from the launcher, with a clean environment, on a scene or on the pipe's frame range and rate.

A DCC must never be a child of the FLUX backend: closing FLUX kills the backend's process tree, and with
it an open Maya with unsaved work. The process start is a port (StartProcess) so the rules stay testable.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_launcher.core.command_line import UnsafeArgumentError, clean_environment
from flux_launcher.core.ports import DefaultScene, EmptySceneStart, StartProcess
from flux_launcher.services.detection import Detector

log = get_logger(__name__)


class Launcher:
    """Launches the DCCs the detector finds."""

    def __init__(
        self,
        detector: Detector,
        start: StartProcess,
        environ: Mapping[str, str],
        empty_scene_start: EmptySceneStart,
        default_scene: DefaultScene,
    ) -> None:
        self._detector = detector
        self._start = start
        self._environ = environ
        self._empty_scene_start = empty_scene_start
        self._default_scene = default_scene

    def clean_environment(self) -> dict[str, str]:
        """The environment a child process gets: as from the Start menu, without the launcher's runtime."""
        return clean_environment(self._environ, windows=os.name == "nt")

    def launch_dcc(self, launcher_key: str, scene: str | None = None, version: str | None = None) -> bool:
        """Start *launcher_key* on *scene* (or its default scene, or empty); True once started.

        With a *version*, that one or nothing: VersionNotInstalledError when this machine lacks it.
        """
        exe = self._detector.resolve_version(launcher_key, version) if version else self._detector.resolve(launcher_key)
        if exe is None:
            log.warning("No executable found for %s", launcher_key)
            return False

        scene = scene or self._default_scene(launcher_key, exe)
        environment = self.clean_environment()
        startup = ()

        # An empty Maya or Houdini starts on the pipe's frame range and rate; a scene keeps its own.
        if not scene:
            startup = self._startup_arguments(launcher_key)
        if startup:
            environment["FLUX_FRAME_START"] = str(self._empty_scene_start.frame_start)
            environment["FLUX_FRAME_END"] = str(self._empty_scene_start.frame_end)
        if startup and self._empty_scene_start.fps:
            environment["FLUX_FPS"] = f"{self._empty_scene_start.fps:g}"

        return self.launch_exe(exe, scene, startup=startup, environment=environment, label=launcher_key)

    def launch_exe(
        self,
        exe: str,
        scene: str | None = None,
        *,
        startup: tuple[str, ...] = (),
        environment: dict[str, str] | None = None,
        label: str | None = None,
    ) -> bool:
        """Start any *exe* (an extension bridge's program, 3ds Max...) like a DCC; True once started."""
        arguments = [exe, *startup]
        if scene:
            arguments.append(scene)
        name = label or Path(exe).name

        try:
            self._start(arguments, environment if environment is not None else self.clean_environment())
        except (OSError, UnsafeArgumentError) as exc:
            log.error("Failed to launch %s: %s", name, exc)
            return False

        log.info("Launched %s: %s (scene: %s)", name, exe, scene)
        return True

    def _startup_arguments(self, launcher_key: str) -> tuple[str, ...]:
        """Arguments running the frame-range script of *launcher_key*, () when it has none or it is missing."""
        arguments = self._empty_scene_start.scripts.get(launcher_key.lower(), ())
        if not arguments:
            return ()

        script = Path(arguments[-1])
        if not script.is_file():
            log.warning("Frame range startup script missing: %s", script)
            return ()
        return arguments

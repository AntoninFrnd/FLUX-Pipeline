"""Opening a saved scene when its software is not running: FLUX starts Maya or Houdini on it."""

from __future__ import annotations

from flux_work import SceneSetup, SceneState, SessionError, WorkRef

from features.launcher import api as launcher


class LaunchSession:
    """The Session of a software that is not running yet: nothing is open in it, so it can only open a scene."""

    def __init__(self, software: str) -> None:
        self._software = software

    def state(self) -> SceneState:
        """No scene."""
        return SceneState(path="", ext="")

    def open(self, path: str) -> None:
        """Start the software on *path*."""
        try:
            started = launcher.launch_dcc(self._software, path)
        except launcher.VersionNotInstalledError as exc:
            raise SessionError(str(exc)) from exc
        if not started:
            raise SessionError(f"{self._software} ne demarre pas")

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Nothing is open to save."""
        raise SessionError(f"{self._software} n'est pas ouvert")

    def new(self, setup: SceneSetup) -> None:
        """A new scene needs the software open."""
        raise SessionError(f"{self._software} n'est pas ouvert")

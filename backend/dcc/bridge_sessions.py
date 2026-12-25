"""The softwares FLUX reaches through a bridge, as flux_work asks for them to save or open a work scene.

Maya and Houdini have their own sessions (dcc.work_sessions). With them, only Blender can start a scene on the frames
of a shot.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any, Protocol

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from flux_work import SceneSetup, SceneState, Session, SessionError, WorkRef

from dcc.blender.client import BlenderClient
from dcc.mari.client import MariClient
from dcc.marvelous.client import marvelous_client
from dcc.nuke.client import NukeClient
from dcc.nuke.nuke_publish import build_script_save_code
from dcc.photoshop import client as photoshop
from dcc.photoshop.photoshop_export import save_active_document
from dcc.substance_designer.client import SubstanceDesignerClient
from dcc.substance_painter.client import SubstancePainterClient
from dcc.zbrush.client import zbrush_client

# Mari archives its whole project: hours on a heavy one.
SAVE_TIMEOUT_S = 4 * 3600.0

_NUKE_STATE = """
name = nuke.root().name()
result = {"path": "" if name == "Root" else name, "ext": ".nknc" if nuke.env.get("nc") else ".nk",
          "software_version": nuke.NUKE_VERSION_STRING, "modified": bool(nuke.root().modified())}
"""


class Bridge(Protocol):
    """The client of a bridge that opens and saves the project of its software."""

    def ping(self) -> dict[str, Any]:
        """{"ok", "version"}."""
        ...

    def verb(self, payload: dict[str, Any], timeout: float = 600.0) -> dict[str, Any]:
        """Send one action, {"ok", "error"}."""
        ...


@dataclass(frozen=True)
class BridgeSession:
    """A software whose bridge answers the open and save_as actions."""

    bridge: Bridge
    ext: str
    replaces_project: bool = True  # False: opening adds to what is open, nothing can be lost

    def state(self) -> SceneState:
        """The open project. A bridge that does not tell its path or its changes leaves them unknown."""
        found = _checked(self.bridge.ping())
        info = self.bridge.verb({"action": "info"}, 20.0)
        modified = info.get("modified") if self.replaces_project else False
        return SceneState(
            path=str(info.get("path") or ""),
            ext=self.ext,
            software_version=str(found.get("version") or ""),
            modified=modified,
        )

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Write the open project to *path*."""
        _checked(self.bridge.verb({"action": "save_as", "path": path}, SAVE_TIMEOUT_S))

    def open(self, path: str) -> None:
        """Open the project *path*; the artist has agreed to leave the open one."""
        _checked(self.bridge.verb({"action": "open", "path": path, "discard": True}, SAVE_TIMEOUT_S))

    def new(self, setup: SceneSetup) -> None:
        """Most bridges cannot make an empty project."""
        raise SessionError("Cree le projet dans le logiciel, puis sauve-le depuis FLUX")


@dataclass(frozen=True)
class BlenderSession(BridgeSession):
    """Blender can also start a scene."""

    def new(self, setup: SceneSetup) -> None:
        """Replace the open scene by the template of the step, or an empty one, with the subject to look at if any."""
        _checked(self.bridge.verb({"action": "new", **asdict(setup)}, SAVE_TIMEOUT_S))


@dataclass(frozen=True)
class ZBrushSession(BridgeSession):
    """ZBrush waits for FLUX with its window frozen: it is freed after each action, even a failed one."""

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Write the open project to *path*."""
        try:
            super().save_as(path, ref, version)
        finally:
            zbrush_client.release()

    def open(self, path: str) -> None:
        """Open the project *path*."""
        try:
            super().open(path)
        finally:
            zbrush_client.release()


@dataclass(frozen=True)
class NukeSession:
    """The Nuke connected to FLUX: its bridge runs code."""

    client: NukeClient

    def state(self) -> SceneState:
        """The open script."""
        return SceneState(**self._run(_NUKE_STATE))

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Write the open script to *path*."""
        self._run(build_script_save_code(path))

    def open(self, path: str) -> None:
        """Replace the open script by *path*."""
        self._run(f"nuke.scriptClear()\nnuke.scriptOpen({json.dumps(path)})\nresult = True")

    def new(self, setup: SceneSetup) -> None:
        """FLUX has no template for Nuke."""
        raise SessionError("Cree le script dans Nuke, puis sauve-le depuis FLUX")

    def _run(self, code: str) -> Any:  # noqa: ANN401 - what the code put in `result`
        return _checked(self.client.run(code, SAVE_TIMEOUT_S)).get("result")


class PhotoshopSession:
    """The running Photoshop. Its open document keeps its own name: the version is a copy."""

    def state(self) -> SceneState:
        """Whether Photoshop runs; opening a document adds a tab, nothing is lost."""
        found = photoshop.status()
        if not found["connected"]:
            raise SessionError("Photoshop n'est pas ouvert")
        return SceneState(path="", ext=".psd", software_version=str(found["version"] or ""))

    def save_as(self, path: str, ref: WorkRef, version: str) -> None:
        """Write a copy of the active document to *path*."""
        _checked(save_active_document(path, ".psd", None))

    def open(self, path: str) -> None:
        """Open *path* in one more tab."""
        _checked(photoshop.open_document(path))

    def new(self, setup: SceneSetup) -> None:
        """FLUX does not choose the size of an image."""
        raise SessionError("Cree le document dans Photoshop, puis sauve-le depuis FLUX")


def bridge_session(software: str, port: int | None = None) -> Session:
    """The running *software*, on *port* when it has several instances."""
    if software == "nuke":
        return NukeSession(NukeClient(port))
    if software == "photoshop":
        return PhotoshopSession()
    if software == "zbrush":
        return ZBrushSession(zbrush_client, ".zpr")
    if software == "substance_painter":
        return BridgeSession(SubstancePainterClient(port), ".spp")
    if software == "substance_designer":
        return BridgeSession(SubstanceDesignerClient(port), ".sbs", replaces_project=False)
    if software == "blender":
        return BlenderSession(BlenderClient(port), ".blend")
    if software == "mari":
        return BridgeSession(MariClient(port), ".mra")
    if software == "marvelous":
        return BridgeSession(marvelous_client, ".zprj")
    raise SessionError(f"FLUX ne pilote pas {software} : ajoute son fichier a la main")


def _checked(answer: dict[str, Any]) -> dict[str, Any]:
    """*answer* when the software did what it was asked."""
    if not answer.get("ok"):
        raise SessionError(str(answer.get("error") or "Le logiciel ne repond pas"))
    return answer

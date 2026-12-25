"""Send a project file into the open Painter, Designer, Mari, ZBrush or Blender.

The kind of import follows the extension, so the artist only picks the file. Maya, Houdini, Nuke, Photoshop and
Marvelous have their own import: they do more than bring a file in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from dcc.blender.client import BlenderClient
from dcc.mari.client import MariClient
from dcc.substance_designer.client import SubstanceDesignerClient
from dcc.substance_painter.client import SubstancePainterClient
from dcc.zbrush.client import zbrush_client

# A heavy model takes minutes to load, and Painter computes its textures again.
IMPORT_TIMEOUT_S = 1800.0

_IMAGES = (".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".hdr", ".psd")
_USD = (".usd", ".usda", ".usdc", ".usdz")

# What the bridge of each software calls each family of files.
_KINDS: dict[str, dict[str, tuple[str, ...]]] = {
    "substance_painter": {"mesh": (".fbx", ".obj", ".abc", ".gltf", ".glb", ".ply", *_USD), "resource": _IMAGES},
    "substance_designer": {"mesh": (".fbx", ".obj", ".abc", *_USD), "bitmap": _IMAGES},
    "mari": {"object": (".obj", ".abc", ".fbx", *_USD), "image": _IMAGES},
    "zbrush": {"mesh": (".obj", ".fbx", ".ply"), "tool": (".ztl",)},
    "blender": {
        "mesh": (".fbx", ".obj", ".abc", ".gltf", ".glb", ".ply", ".stl", ".vdb", *_USD),
        "image": _IMAGES,
        "scene": (".blend",),
    },
}


class ImportFailedError(RuntimeError):
    """The software refused the file or does not answer."""


class Bridge(Protocol):
    """The client of a bridge that knows the import action."""

    def verb(self, payload: dict[str, object], timeout: float = 600.0) -> dict[str, object]:
        """Send one action, {"ok", "error"}."""
        ...


def import_kind(software: str, path: Path) -> str:
    """How *software* takes the file *path*; empty when it cannot."""
    for kind, extensions in _KINDS.get(software, {}).items():
        if path.suffix.lower() in extensions:
            return kind
    return ""


def import_file(software: str, path: Path) -> None:
    """Bring *path* into the open *software*."""
    kind = import_kind(software, path)
    if not kind:
        raise ImportFailedError(f"Ce logiciel ne lit pas les fichiers {path.suffix}")
    payload: dict[str, object] = {"action": "import", "kind": kind, "path": path.as_posix()}
    try:
        answer = _bridge(software).verb(payload, IMPORT_TIMEOUT_S)
    finally:
        if software == "zbrush":
            # ZBrush waits for FLUX with its window frozen until it is freed.
            zbrush_client.release()
    if not answer.get("ok"):
        raise ImportFailedError(str(answer.get("error") or "Le logiciel ne repond pas"))


def _bridge(software: str) -> Bridge:
    if software == "substance_painter":
        return SubstancePainterClient()
    if software == "substance_designer":
        return SubstanceDesignerClient()
    if software == "mari":
        return MariClient()
    if software == "blender":
        return BlenderClient()
    return zbrush_client

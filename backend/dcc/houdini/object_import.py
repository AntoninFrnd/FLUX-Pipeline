"""Import a file as Houdini objects when a geometry node would lose what it holds: cameras, animated objects.

Measured in hython 22.0.474 (2026-12-23) with files written by Maya and by Houdini:

* the Alembic SOP reads meshes only: a camera needs the Alembic Archive object, which builds the whole hierarchy;
* the KineFX character import reads one point of a prop, and fails on a camera or a bare skeleton: only an FBX with
  skinned meshes goes through it, any other uses Houdini's own FBX import.

Both keep the numbers of the file: FLUX converts no unit.

The file may be a portable ``$FLUX/...`` path: the node stores it as is, the checks read the real file behind it.
"""

from __future__ import annotations

import mmap
from pathlib import Path
from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path
from core.paths import from_flux_token
from flux_runtime.logs import get_logger

from dcc.houdini.client import HoudiniClient, houdini_client

log = get_logger(__name__)

# Written by every FBX that binds a mesh to joints, binary or text.
_FBX_SKIN_MARK = b"Cluster"

# Run inside Houdini, after the lines that set FILE and NAME.
_FBX_CODE = """
import hou

node, messages = hou.hipFile.importFBX(FILE, suppress_save_prompt=True)
if node is None:
    raise RuntimeError("FBX import failed: %s" % messages)
node.setSelected(True, clear_all_selected=True)
result = {"node_path": node.path(), "node_type": "fbx_objects", "mode": "objects", "resolved_path": FILE,
          "file_set": True}
"""

_ABC_CODE = """
import _alembic_hom_extensions as alembic
import hou


def has_camera(entry):
    name, kind, children = entry[:3]
    return kind == "camera" or any(has_camera(child) for child in children)


if has_camera(alembic.alembicGetSceneHierarchy(hou.text.expandString(FILE), "/")):
    node = hou.node("/obj").createNode("alembicarchive", node_name=NAME)
    node.parm("fileName").set(FILE)
    node.parm("buildHierarchy").pressButton()
    node.setSelected(True, clear_all_selected=True)
    result = {"node_path": node.path(), "node_type": "alembicarchive", "mode": "objects", "resolved_path": FILE,
              "file_set": True}
else:
    result = {"node_path": ""}
"""


def import_as_objects(
    file_path: str | Path, node_name: str, *, client: HoudiniClient | None = None
) -> dict[str, Any] | None:
    """Import *file_path* into /obj when it needs objects; None when a geometry node is enough."""
    path = Path(file_path)
    extension = path.suffix.lower()
    if extension == ".abc":
        code = _ABC_CODE
    elif extension == ".fbx" and not _has_skin(from_flux_token(path)):
        code = _FBX_CODE
    else:
        return None

    file_text = str(file_path).replace("\\", "/")
    response = (client or houdini_client).run(f"FILE = {file_text!r}\nNAME = {node_name!r}\n{code}")
    if not response.get("ok"):
        log.error("Object import of %s failed: %s", path.name, response.get("error"))
        # An Alembic whose hierarchy cannot be read still goes to the Alembic SOP, which reports its own error.
        return None if extension == ".abc" else response

    result: dict[str, Any] = response.get("result") or {}
    if not result.get("node_path"):
        return None
    log.info("Object import %s -> %s", path.name, result["node_path"])
    return response


def _has_skin(path: Path) -> bool:
    try:
        with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as content:
            return content.find(_FBX_SKIN_MARK) >= 0
    except (OSError, ValueError) as exc:
        # An unreadable or empty file: Houdini says what is wrong with it.
        log.warning("FBX not read before its import %s: %s", path, exc)
        return False

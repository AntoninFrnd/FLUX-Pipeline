"""Import a file of the project into the running Nuke.

An image or a sequence becomes a Read, a geometry a ReadGeo, a script has its nodes pasted. The builders of code are
pure, so they are tested without Nuke; only `_import_file` talks to it, through the run(code) of the bridge.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from dcc.nuke.client import nuke_client

# Project default read colorspace (see .nuke/init.py: Read nodes = "rendering").
DEFAULT_READ_COLORSPACE = "rendering"

_SCRIPT_EXTS = {".nk", ".nknc"}
_GEOMETRY_EXTS = {".abc", ".fbx", ".obj", ".usd", ".usda", ".usdc", ".usdz"}


def import_path_into_nuke(
    project: str,
    rel_path: str,
    first: int | None = None,
    last: int | None = None,
    colorspace: str = DEFAULT_READ_COLORSPACE,
) -> dict[str, Any]:
    """Import the file picked in the Folder Manager. Returns {ok, node, path} or {ok: False, error}."""
    from core.paths import get_project_path  # noqa: PLC0415  loaded on use
    from features.importer.api import picked_file  # noqa: PLC0415  loaded on use

    return _import_file(picked_file(get_project_path(project) / rel_path), first, last, colorspace)


def import_into_nuke(
    project: str,
    entity: dict[str, Any],
    version: str = "live",
    first: int | None = None,
    last: int | None = None,
    colorspace: str = DEFAULT_READ_COLORSPACE,
) -> dict[str, Any]:
    """Import what *entity* (importer ENTITY_KEYS) published at *version*, 'live' or vNNN. Same answer as above."""
    from core.paths import get_project_path  # noqa: PLC0415  loaded on use
    from features.importer.api import resolve_import_path  # noqa: PLC0415  loaded on use

    return _import_file(resolve_import_path(get_project_path(project), entity, version), first, last, colorspace)


def _import_file(
    resolved: Mapping[str, object], first: int | None, last: int | None, colorspace: str
) -> dict[str, Any]:
    if not resolved.get("ok"):
        return {"ok": False, "error": str(resolved.get("error") or "Aucun fichier à importer")}

    path = str(resolved["path"])
    code = _import_code(resolved, path, first, last, colorspace)
    answer = nuke_client.run(code)
    if not answer.get("ok"):
        return {"ok": False, "error": answer.get("error", "Nuke run failed")}
    return {"ok": True, "node": answer.get("result"), "path": path}


def _import_code(
    resolved: Mapping[str, object], path: str, first: int | None, last: int | None, colorspace: str
) -> str:
    extension = Path(path).suffix.lower()
    if extension in _SCRIPT_EXTS:
        return build_paste_code(path)
    if extension in _GEOMETRY_EXTS:
        return build_geometry_code(path)
    if not resolved.get("is_sequence"):
        return build_read_node_code(path, first, last, colorspace)

    # The frames asked by the caller win over the ones found on disk.
    first = cast("int", resolved["first"]) if first is None else first
    last = cast("int", resolved["last"]) if last is None else last
    return build_read_node_code(str(resolved["frame_pattern"]), first, last, colorspace)


def build_paste_code(file_path: str) -> str:
    """Nuke Python that pastes the nodes of a script beside the ones already there; ``result`` = how many came."""
    return "\n".join(
        [
            "_before = len(nuke.allNodes())",
            f"nuke.nodePaste({_nuke_path(file_path)})",
            "result = f'{len(nuke.allNodes()) - _before} nodes'",
        ]
    )


def build_geometry_code(file_path: str) -> str:
    """Nuke Python that reads a geometry; ``result`` = the name of its node."""
    return f"_r = nuke.nodes.ReadGeo2(file={_nuke_path(file_path)})\nresult = _r.name()"


def build_read_node_code(
    file_path: str,
    first: int | None = None,
    last: int | None = None,
    colorspace: str = DEFAULT_READ_COLORSPACE,
) -> str:
    """Return Nuke Python that creates a Read node for *file_path* and sets
    ``result`` to its node name.

    Pure string builder: no Nuke needed, so it is unit-testable. Paths use forward
    slashes (Nuke's convention) and every value goes through json.dumps so quotes
    and backslashes are escaped safely. When *first*/*last* are given (EXR sequence)
    the frame range is set on the node.
    """
    fp = _nuke_path(file_path)
    cs = json.dumps(colorspace)
    lines = [
        f"_r = nuke.nodes.Read(file={fp})",
        # A Nuke without the colour roles of the project keeps its own default.
        "_spaces = [_v.split('\\t')[0] for _v in _r['colorspace'].values()]",
        f"if {cs} in _spaces: _r['colorspace'].setValue({cs})",
    ]
    if first is not None and last is not None:
        lines.append(f"_r['first'].setValue({int(first)})")
        lines.append(f"_r['origfirst'].setValue({int(first)})")
        lines.append(f"_r['last'].setValue({int(last)})")
        lines.append(f"_r['origlast'].setValue({int(last)})")
    lines.append("result = _r.name()")
    return "\n".join(lines)


def _nuke_path(file_path: str) -> str:
    """A path written as a Python string, with the forward slashes Nuke wants."""
    return json.dumps(file_path.replace("\\", "/"))

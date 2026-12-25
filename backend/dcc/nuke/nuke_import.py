# nuke_import.py — build a Nuke Read node for a FLUX-published file (V6 B1).
#
# Level 2 import: FLUX resolves a published path (same token logic as the importer)
# and asks the in-Nuke bridge to create a Read node for it, with the project default
# read colorspace. FLUX never renders; it only wires the Read to a published file.
#
# The code builder is pure (no Nuke), so it is unit-testable; only import_into_nuke
# talks to the running Nuke through the generic run(code) bridge.

from __future__ import annotations

import json
from typing import Any, cast

from flux_runtime.logs import get_logger

from dcc.nuke.client import nuke_client

log = get_logger(__name__)

# Project default read colorspace (see .nuke/init.py: Read nodes = "rendering").
DEFAULT_READ_COLORSPACE = "rendering"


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
    fp = json.dumps(str(file_path).replace("\\", "/"))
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


def import_path_into_nuke(
    project: str,
    rel_path: str,
    first: int | None = None,
    last: int | None = None,
    colorspace: str = DEFAULT_READ_COLORSPACE,
) -> dict[str, Any]:
    """Create a Read node in Nuke for a project-relative file path.

    Used by the Folder Manager right-click ("Envoyer vers Nuke"), which has a
    concrete file rather than tokens. Returns {ok, node, path} or {ok: False, error}.
    """
    from core.paths import get_project_path  # noqa: PLC0415  loaded on use

    project_path = get_project_path(project)
    file_path = project_path / rel_path.replace("/", "\\")
    if not file_path.exists():
        return {"ok": False, "error": f"fichier introuvable: {rel_path}"}

    code = build_read_node_code(str(file_path), first, last, colorspace)
    res = nuke_client.run(code)
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error", "Nuke run failed")}
    return {"ok": True, "node": res.get("result"), "path": str(file_path)}


def import_into_nuke(
    project: str,
    entity: dict[str, Any],
    version: str = "live",
    first: int | None = None,
    last: int | None = None,
    colorspace: str = DEFAULT_READ_COLORSPACE,
) -> dict[str, Any]:
    """Resolve a published file from an entity (importer_resolve.ENTITY_KEYS) at
    *version* ('live' or vNNN) and create a Read node in Nuke.

    Returns {ok, node, path} on success, or {ok: False, error}.
    """
    from core.paths import get_project_path  # noqa: PLC0415  loaded on use
    from features.importer.api import resolve_import_path  # noqa: PLC0415  loaded on use

    resolved = cast("dict[str, Any]", resolve_import_path(get_project_path(project), entity, version))
    if not resolved.get("ok"):
        return {"ok": False, "error": resolved.get("error", "path not resolved")}

    # For a frame sequence, feed Nuke the printf frame pattern (base.%04d.ext) and the
    # resolved first/last so the Read reads the whole range, not a single frame. The
    # caller's explicit first/last still win when provided.
    read_path = resolved["path"]
    if resolved.get("is_sequence"):
        read_path = resolved.get("frame_pattern", read_path)
        if first is None:
            first = resolved.get("first")
        if last is None:
            last = resolved.get("last")

    code = build_read_node_code(read_path, first, last, colorspace)
    res = nuke_client.run(code)
    if not res.get("ok"):
        return {"ok": False, "error": res.get("error", "Nuke run failed")}
    return {"ok": True, "node": res.get("result"), "path": resolved["path"]}

"""Where a file belongs in the choices of the import node of Houdini: an assembled file, a publish or a free path."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flux_naming.constants import DECOR_TYPE, LIVE_LABEL


def _kind_of(entity: dict[str, Any]) -> str:
    """The kind of an item: the start of its key."""
    if entity.get("shot"):
        return "shot"
    return "assembly" if entity["type"] == DECOR_TYPE else "component"


def importer_source_for_file(project_path: str | Path, file: str | Path) -> dict[str, Any]:
    """flux_importer HDA parms that point at *file* (2026-09-17: "Ouvrir dans
    Houdini" must give an importer whose asset can be changed).

    * assembled asset, decor or shot                         -> {"source_mode": "library", ...}
    * step publish the tokens resolve back to                -> {"source_mode": "tokens", "flux_<key>"...}
    * anything else (a sublayer, a free file)                 -> {"source_mode": "file", "free_path"}
    """
    from features.importer.api import ENTITY_KEYS, path_to_tokens, resolve_import_path
    from features.usd.component_file import entity_of_file

    project = Path(str(Path(project_path).resolve()))
    target = Path(str(Path(file).resolve()))

    assembled = entity_of_file(project, target)
    if assembled is not None:
        kind = _kind_of(assembled)
        name = f"{assembled['seq']}/{assembled['shot']}" if kind == "shot" else assembled["name"]
        return {"source_mode": "library", "lib_item": f"{kind}:{name}"}

    try:
        rel_parts = list(target.relative_to(project).parts)
    except ValueError:
        rel_parts = []
    tok = path_to_tokens(project, rel_parts) if rel_parts else {}
    if tok.get("step") and tok.get("task") and (tok.get("name") or tok.get("shot")):
        version = tok.get("version") or LIVE_LABEL
        entity = {k: tok[k] for k in ENTITY_KEYS}
        r = resolve_import_path(project, entity, version)
        if r.get("ok") and r.get("path") and Path(str(Path(r["path"]).resolve())) == target:
            return {"source_mode": "tokens", **{f"flux_{k}": entity[k] for k in ENTITY_KEYS},
                    "flux_version": version}
    return {"source_mode": "file", "free_path": str(file)}

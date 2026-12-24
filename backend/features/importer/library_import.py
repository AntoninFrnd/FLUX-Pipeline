"""The assembled USD files of the project (assets, decors, shots) and the free paths, for the importers of the DCCs.

The importer node of Houdini has three sources: the tokens of the project, this library, and a free path. This module
serves the last two: the items of its menus, then the file of an item with what the node must know to read it (does it
hold a skeleton, where does it go in the scene). An assembled file has no version: it follows `live/`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.logger import get_logger
from features.importer.usd_probe import probe_usd
from flux_naming.constants import LIVE_LABEL

log = get_logger(__name__)


def library_items(project_path: str | Path) -> list[dict[str, Any]]:
    """[{"key": "component:<name>" | "assembly:<name>" | "shot:<seq>/<shot>", "label", "name",
    "kind": "asset" | "decor" | "shot", "type", "seq", "versions": ["live"]}], those that are assembled.

    kind / type / seq feed the Type, Classe and Sequence menus of the importer: one flat menu was unreadable.
    """
    from core.tokens_store import load_tokens, shot_keys
    from features.usd.component_file import asset_tokens, shot_tokens
    from flux_naming import layout

    project = Path(project_path)
    assets: list[dict[str, Any]] = []
    decors: list[dict[str, Any]] = []
    for name in sorted(load_tokens(project)["name"]):
        entity = asset_tokens(project, name)
        if not layout.usd_entry_file(project, entity).is_file():
            continue
        kind = _kind_of(entity)
        item = {"key": f"{kind}:{name}", "name": name, "label": f"{kind.capitalize()}  {name}",
                "type": entity["type"], "seq": "", "versions": [LIVE_LABEL]}
        if kind == "assembly":
            decors.append({**item, "kind": "decor"})
        else:
            assets.append({**item, "kind": "asset"})

    shots: list[dict[str, Any]] = []
    for seq, shot in shot_keys(project):
        if layout.usd_entry_file(project, shot_tokens(project, seq, shot)).is_file():
            shots.append({"key": f"shot:{seq}/{shot}", "name": shot, "label": f"Shot  {seq} {shot}",
                          "kind": "shot", "type": "", "seq": seq, "versions": [LIVE_LABEL]})
    return [*assets, *decors, *shots]


def _kind_of(entity: dict[str, Any]) -> str:
    """The kind of an item: the start of its key."""
    from flux_naming.constants import DECOR_TYPE

    if entity.get("shot"):
        return "shot"
    return "assembly" if entity["type"] == DECOR_TYPE else "component"


def _entity_of_key(project: Path, key: str) -> dict[str, Any]:
    """The name slots of the item *key*. Raises ValueError when it names nothing of the project."""
    from features.usd.component_file import asset_tokens, shot_tokens

    kind, _, name = key.partition(":")
    seq, _, shot = name.partition("/")
    entity = shot_tokens(project, seq, shot) if kind == "shot" else asset_tokens(project, name)
    if _kind_of(entity) != kind:
        raise ValueError(f"not a {kind}: {name}")
    return entity


def resolve_library_item(project_path: str | Path, key: str, version: str = "live") -> dict[str, Any]:
    """Return {"ok", "path", "kind", "has_skel", "prim_path"} or {"ok": False, "error"}."""
    from flux_naming import layout

    project = Path(project_path)
    try:
        entity = _entity_of_key(project, key or "")
    except ValueError:
        return {"ok": False, "error": f"Element de bibliotheque invalide : {key!r}"}
    if version != LIVE_LABEL:
        return {"ok": False, "error": f"{key} n'a pas de version {version} : un fichier assemble suit toujours live"}
    path = layout.usd_entry_file(project, entity)
    if not path.is_file():
        return {"ok": False, "error": f"{key} n'est pas encore assemble : publier un departement en USD"}
    kind = _kind_of(entity)
    if kind == "shot":
        # A shot is a whole scene: it is sublayered, never referenced under a prim.
        return {"ok": True, "path": str(path), "kind": kind, "has_skel": False, "prim_path": "/assets"}
    return {"ok": True, "path": str(path), "kind": kind, **_skel(path)}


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
        return {"source_mode": "library", "lib_item": f"{kind}:{name}", "lib_version": LIVE_LABEL}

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


def probe_file(path: str | Path) -> dict[str, Any]:
    """Free path mode: expand a ``$FLUX/...`` token, check it exists, report skeleton."""
    from core.paths import from_flux_token

    raw = str(path or "").strip()
    if not raw:
        return {"ok": False, "error": "Chemin vide"}
    real = from_flux_token(raw) if raw.startswith("$FLUX") else Path(raw)
    if not real.is_file():
        return {"ok": False, "error": f"Fichier introuvable : {raw}"}
    return {"ok": True, "path": raw, **_skel(real)}


def _skel(path: Path) -> dict:
    """{"has_skel", "prim_path"}: prim_path is where a LOP importer puts the file
    (/assets/<X> for an asset, /sets/<X> for a decor), "" for a non-USD file."""
    if path.suffix.lower() not in (".usd", ".usda", ".usdc", ".usdz"):
        return {"has_skel": False, "prim_path": ""}
    from features.importer.usd_probe import reference_prim_path

    info = probe_usd(path)
    return {"has_skel": bool(info.get("has_skel")), "prim_path": reference_prim_path(info)}


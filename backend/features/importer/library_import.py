# library_import.py — USD library (components / decors / shot stages) for DCC importers.
#
# The Houdini flux_importer HDA has three sources (2026-09-17): project tokens,
# the USD library (same data as FLUX "Bibliotheque"), and a free file path. This
# module serves the last two: compact menu items, and item/version -> file + the
# facts (skeleton) the HDA needs to pick usdimport vs KineFX character import.
# Library files are generated USD products (ADR 0097): {entity}/usd/{product}/{vNNN|live}/,
# an assembled asset has no version: {asset}/usd/component/main/.

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.logger import get_logger
from features.importer.usd_probe import probe_usd
from flux_naming.constants import LIVE_LABEL, PRODUCT_COMPONENT
from flux_naming.naming import project_token

log = get_logger(__name__)

# Library item kind (key prefix) <-> generated USD product.
_PRODUCT_OF_KIND = {"component": "component", "assembly": "assembly", "shot": "stage"}
_KIND_OF_PRODUCT = {v: k for k, v in _PRODUCT_OF_KIND.items()}


def _versions(versions) -> list[str]:
    return [LIVE_LABEL] + sorted(versions or [], reverse=True)


def library_items(project_path: str | Path) -> list[dict[str, Any]]:
    """[{"key": "component:<name>" | "assembly:<name>" | "shot:<seq>/<shot>", "label", "name",
    "kind": "asset" | "decor" | "shot", "type", "seq", "versions": ["live", "vNNN"...]}].

    kind / type / seq feed the importer's Type, Classe and Sequence menus (the maintainer
    2026-09-19: one flat menu was unreadable). Shots are listed once their stage
    exists (ADR 0020)."""
    from features.usd_assembler.library import build_library

    lib = build_library(project_path)
    items: list[dict] = []
    for comp in lib.get("components", []):
        items.append({"key": f"component:{comp['name']}", "name": comp["name"],
                      "label": f"Component  {comp['name']}", "kind": "asset",
                      "type": comp.get("type") or "", "seq": "", "versions": _versions([])})
    for asm in lib.get("assemblies", []):
        items.append({"key": f"assembly:{asm['name']}", "name": asm["name"],
                      "label": f"Assembly  {asm['name']}", "kind": "decor",
                      "type": asm.get("type") or "", "seq": "", "versions": _versions(asm.get("versions"))})
    items += _shot_items(project_path)
    return items


def _shot_items(project_path: str | Path) -> list[dict]:
    from core.tokens_store import shot_keys
    from features.usd_assembler import shot_stage as ss

    items = []
    for seq, shot in shot_keys(Path(project_path)):
        versions = ss.stage_versions(project_path, seq, shot)
        if not versions and not ss.live_file(project_path, seq, shot).is_file():
            continue
        items.append({"key": f"shot:{seq}/{shot}", "name": shot, "label": f"Shot  {seq} {shot}",
                      "kind": "shot", "type": "", "seq": seq, "versions": _versions(versions)})
    return items


def _item_entity(project: Path, kind: str, name: str) -> dict | None:
    """Product tokens {project, type, name} or {project, ep, seq, shot} of a library item."""
    from core.tokens_store import load_tokens
    from features.usd_assembler import shot_stage as ss
    from flux_naming.tokens import type_of_name

    if kind == "shot":
        seq, _, shot = name.partition("/")
        return ss.shot_tokens(project, seq, shot) if seq and shot else None
    type_ = type_of_name(load_tokens(project) or {}, name)
    if type_ is None or (type_ == "set") != (kind == "assembly"):
        return None
    return {"project": project_token(project), "type": type_, "name": name}


def resolve_library_item(project_path: str | Path, key: str, version: str = "live") -> dict[str, Any]:
    """Return {"ok", "path", "kind", "has_skel", "prim_path"} or {"ok": False, "error"}.
    *version*: "live" (the ADR 0017 pointer layer) or a frozen vNNN; an asset has only "live"."""
    from features.usd.component_file import component_file
    from flux_naming import layout
    from flux_naming.naming import is_version_label

    project = Path(project_path)
    kind, _, name = (key or "").partition(":")
    product = _PRODUCT_OF_KIND.get(kind)
    entity = _item_entity(project, kind, name) if product and name else None
    if entity is None:
        return {"ok": False, "error": f"Element de bibliotheque invalide : {key!r}"}
    if not is_version_label(version or ""):
        return {"ok": False, "error": f"Version invalide : {version!r}"}
    if kind == "component" and version != LIVE_LABEL:
        return {"ok": False, "error": f"{key} n'a pas de version {version} : un asset suit toujours live"}
    path = (component_file(project, entity) if kind == "component"
            else layout.product_file(project, entity, product, version))
    if not path.is_file():
        what = f"Stage du shot {name.replace('/', ' ')}" if kind == "shot" else f"Fichier de {key}"
        return {"ok": False, "error": f"{what} {version} introuvable"
                                      + (" (le generer depuis la page USD)" if kind == "shot" else "")}
    if kind == "shot":
        # A shot stage is a whole scene: it is sublayered, never referenced under a prim.
        return {"ok": True, "path": str(path), "kind": kind, "has_skel": False, "prim_path": "/assets"}
    return {"ok": True, "path": str(path), "kind": kind, **_skel(path)}


def product_of_file(project_path: str | Path, file: str | Path) -> dict | None:
    """parse_product_filename() of *file* when it is the vNNN entry or the live/ layer of a
    generated USD product of the project (its path is rebuilt from its name), or an assembled
    asset ({"product", "name", "version": "live"}). Else None."""
    from features.usd.component_file import asset_of_component
    from flux_naming import layout
    from flux_naming.naming import parse_product_filename

    project, target = Path(project_path), Path(file)
    asset = asset_of_component(project, target)
    if asset is not None:
        return {"product": PRODUCT_COMPONENT, "name": asset, "version": LIVE_LABEL}
    parsed = parse_product_filename(target.name)
    if not parsed or parsed["project"] != project_token(project):
        return None
    expected = layout.product_file(project, parsed, parsed["product"], parsed["version"], parsed["extension"])
    return parsed if expected.resolve() == target.resolve() else None


def importer_source_for_file(project_path: str | Path, file: str | Path) -> dict[str, Any]:
    """flux_importer HDA parms that point at *file* (2026-09-17: "Ouvrir dans
    Houdini" must give an importer whose asset can be changed).

    * component / assembly / shot stage entry (live or vNNN) -> {"source_mode": "library", ...}
    * step publish the tokens resolve back to                -> {"source_mode": "tokens", "flux_<key>"...}
    * anything else (a sublayer, a free file)                 -> {"source_mode": "file", "free_path"}
    """
    from features.importer.api import ENTITY_KEYS, path_to_tokens, resolve_import_path
    project = Path(str(Path(project_path).resolve()))
    target = Path(str(Path(file).resolve()))

    product = product_of_file(project, target)
    kind = _KIND_OF_PRODUCT.get((product or {}).get("product", ""))
    if kind:
        name = f"{product['seq']}/{product['shot']}" if kind == "shot" else product["name"]
        return {"source_mode": "library", "lib_item": f"{kind}:{name}", "lib_version": product["version"]}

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


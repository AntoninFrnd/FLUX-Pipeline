# library.py — what already exists in a project for the USD assembler default view
# (USD_ASSEMBLER_V2 step A2): components (ADR 0023, product usd/component of an asset,
# ADR 0097 point 3) and decors (assets of type set, product usd/assembly), with their
# versions, files, broken links and "used by". Reads layers with Sdf only (no stage composition), so a large project lists
# quickly.

from __future__ import annotations

from pathlib import Path

from core.logger import get_logger
from flux_naming.constants import LIVE_LABEL
from flux_naming.tokens import names_of_type, type_of_name

from . import component_auto as ca
from .component_auto import COMPONENT_EXT, SET_TYPE

log = get_logger("usd_assembler.library")

_MAX_DEPTH = 3   # /<assembly>/<type>/<instance>


def _tokens_of(tokens: dict, name: str) -> dict[str, str]:
    """{category: value} the UI sorts / filters an asset by: its type token (ADR 0097,
    tokens carry no folder, so no other category classifies an asset). Never a prim
    name, a vNNN or a live/ pointer. Empty when *name* is unknown to tokens.json."""
    type_ = type_of_name(tokens, name)
    return {"type": type_} if type_ else {}


def token_keys(entries: list[dict]) -> list[str]:
    """Categories present on at least one entry, type first then alphabetical."""
    keys = {k for e in entries for k in (e.get("tokens") or {})}
    return sorted(keys, key=lambda k: (k != "type", k))


def _component_info(project: Path, tokens: dict, name: str, parent: Path, base: str,
                    versions: list[str]) -> dict:
    """One created component (ADR 0023): recipe, what each file resolves to now, proposals."""
    from core.publish_store import live_pointer as lp

    from . import component_recipe as cr

    pointer = lp.read_live(parent, base, COMPONENT_EXT)
    current = (pointer or {}).get("version") or versions[-1]
    entry = parent / current / f"{base}_{current}{COMPONENT_EXT}"
    broken = ca.unreadable_versions(parent, base)
    if current in broken:
        # live/ points at an unreadable version: show the last one that reads.
        fallback = ca.latest_entry(parent, base)
        if fallback is not None:
            entry, current = fallback, fallback.parent.name
    notes: list[str] = []
    if broken:
        notes.append(f"version(s) illisible(s) ignoree(s) : {', '.join(broken)} (ecriture "
                     f"interrompue ou fichier OneDrive pas encore synchronise), {current} utilisee")
    composed = ca.entry_signature(entry)
    warnings: list[str] = []
    try:
        recipe = ca.current_recipe(project, name) or cr.empty_recipe([])
        resolved, warnings = ca.resolve_files(project, name, recipe)
        # A new link may come from any step of the project (ADR 0024).
        proposed = ca.proposed_files(project, name, recipe, ca.available_steps(project))
    except Exception as exc:          # unreadable publish tree: list the component anyway
        log.info("Library: component %s unreadable: %s", name, exc)
        recipe, resolved, proposed = cr.empty_recipe([]), {}, []
        warnings = [f"component illisible : {exc}"]
    files = []
    for f in recipe["files"]:
        res = resolved.get(f["id"])
        files.append({**f, "resolved_version": res["version"] if res else None,
                      "composed_version": (composed.get(f["id"]) or {}).get("version"),
                      "found": res is not None,
                      # the prim it resolves to changed since (e.g. a wrong defaultPrim fixed)
                      "prim_changed": bool(res and f["id"] in composed
                                           and (composed[f["id"]].get("prim") or "") != res["prim"])})
    stale = any(f["found"] and (f["resolved_version"] != f["composed_version"] or f["prim_changed"])
                for f in files) or set(composed) - set(resolved)
    live = pointer["path"] if pointer else None
    return {
        "name": name, "type": type_of_name(tokens, name), "tokens": _tokens_of(tokens, name),
        "state": "stale" if stale else ("ok" if files else "empty"),
        "version": current, "versions": versions,
        "blocks": recipe.get("blocks") or [],
        "steps": recipe["steps"], "files": files, "proposed": proposed,
        "variant_sets": ca.entry_variant_sets(entry),
        "warnings": notes + warnings + cr.warnings(recipe),
        "dir": str(parent), "live": str(live) if live else None,
        "used_by": [],
    }


def _component_of(project: Path, tokens: dict, name: str) -> dict | None:
    """Library entry of the component of *name*, None when it has none (or is a decor)."""
    if type_of_name(tokens, name) in (None, SET_TYPE):
        return None
    parent, base = ca.component_dir(project, name), ca.component_base(project, name)
    versions = ca.component_versions(parent, base)
    return _component_info(project, tokens, name, parent, base, versions) if versions else None


def list_components(project_path: str | Path) -> list[dict]:
    """Components created in the project (ADR 0023: never proposed automatically).

    A decor (an asset of type set, its USD is an assembly) is listed by list_assemblies."""
    from core.tokens_store import load_tokens

    project = Path(project_path)
    tokens = load_tokens(project) or {}
    out = [_component_of(project, tokens, name) for name in sorted(tokens.get("name", {}))]
    return [c for c in out if c is not None]


def creatable_components(project_path: str | Path, components: list[dict]) -> list[str]:
    """Asset names a component can be created for: no component yet, not a decor."""
    from core.tokens_store import load_tokens

    tokens = load_tokens(Path(project_path)) or {}
    taken = {c["name"] for c in components} | set(names_of_type(tokens, SET_TYPE))
    return [n for n in sorted(tokens.get("name", {})) if n not in taken]


def _instances(layer, file: Path, components: dict[Path, str]) -> list[dict]:
    """Instances of an assembly contents layer: /{set}/{type}/{instance} references."""
    from pxr import Sdf

    out: list[dict] = []

    def _walk(spec, depth: int) -> None:
        for child in spec.nameChildren:
            items = list(child.referenceList.GetAddedOrExplicitItems())
            items += list(child.payloadList.GetAddedOrExplicitItems())
            for item in items:
                raw = item.assetPath
                target = Path(raw) if Path(raw).is_absolute() else (file.parent / raw)
                target = Path(str(target.resolve()))
                out.append({
                    "prim": child.path.pathString, "asset_path": raw,
                    # component product dir = parent of its vNNN/ or live/ folder
                    "component": components.get(target.parent.parent),
                    "broken": not target.exists(),
                    "follows_live": target.parent.name == LIVE_LABEL,
                    # variantSet choices this instance picked (empty = component default)
                    "choices": {str(k): str(v) for k, v in dict(child.variantSelections).items()},
                })
            if not items and depth < _MAX_DEPTH:
                _walk(child, depth + 1)

    root = layer.GetPrimAtPath(Sdf.Path(f"/{layer.defaultPrim}")) if layer.defaultPrim else None
    if root is not None:
        _walk(root, 1)
    return out


def _pinned_layout_version(payload: Path) -> str | None:
    """vNNN of the layout product sublayered by an assembly version payload (None if none)."""
    from pxr import Sdf

    from flux_naming.constants import PRODUCT_LAYOUT
    from flux_naming.naming import parse_product_filename

    layer = Sdf.Layer.OpenAsAnonymous(str(payload)) if payload.is_file() else None
    for sub in (layer.subLayerPaths if layer is not None else []):
        parsed = parse_product_filename(Path(sub).name)
        if parsed and parsed["product"] == PRODUCT_LAYOUT:
            return parsed["version"]
    return None


def list_assemblies(project_path: str | Path, components: list[dict] | None = None) -> list[dict]:
    """Decors of the project (assets of type set) that have an assembly version."""
    from pxr import Sdf

    from core.tokens_store import load_tokens
    from core.publish_store import live_pointer as lp

    from . import assembly_v2 as av

    project = Path(project_path)
    tokens = load_tokens(project) or {}
    comp_dirs = {Path(str(Path(c["dir"]).resolve())): c["name"] for c in (components or [])}
    out: list[dict] = []
    for name in names_of_type(tokens, SET_TYPE):
        entry = av.current_entry(project, name)
        if entry is None:
            continue
        parent, base = av.assembly_dir(project, name), av.assembly_base(project, name)
        contents = entry.parent / f"{base}_contents{av.ASSEMBLY_EXT}"
        layer = Sdf.Layer.OpenAsAnonymous(str(contents)) if contents.is_file() else None
        instances = _instances(layer, contents, comp_dirs) if layer is not None else []
        live = lp.read_live(parent, base, av.ASSEMBLY_EXT)
        layout_live = lp.read_live(av.layout_dir(project, name), av.layout_base(project, name), av.ASSEMBLY_EXT)
        out.append({"name": name, "type": SET_TYPE, "tokens": _tokens_of(tokens, name),
                    "file": str(live["path"] if live else entry),
                    "version": entry.parent.name,
                    "versions": av.assembly_versions(parent, base),
                    "dir": str(parent),
                    "layout": str(layout_live["path"]) if layout_live else None,
                    "layout_version": _pinned_layout_version(
                        entry.parent / f"{base}_payload{av.ASSEMBLY_EXT}"),
                    "instances": instances,
                    "broken": sum(1 for i in instances if i["broken"])})
    return out


def build_library(project_path: str | Path) -> dict:
    """{"components", "assemblies", "creatable", "steps", ...} with components' ``used_by``."""
    from . import component_recipe as cr

    components = list_components(project_path)
    assemblies = list_assemblies(project_path, components)
    by_name = {c["name"]: c for c in components}
    for asm in assemblies:
        for inst in asm["instances"]:
            comp = by_name.get(inst["component"] or "")
            if comp is not None and asm["name"] not in comp["used_by"]:
                comp["used_by"].append(asm["name"])
    return {"components": components, "assemblies": assemblies,
            "creatable": creatable_components(project_path, components),
            "steps": ca.available_steps(project_path),
            # Token categories the UI can sort / filter by (retake 03).
            "token_keys": token_keys(components + assemblies),
            # The UI offers only what the backend accepts (one source of truth).
            "rules": {"kinds": list(cr.KINDS),
                      "default_kind": dict(cr.DEFAULT_KIND),
                      "targets": {k: sorted(v) for k, v in cr.TARGET_KINDS.items()},
                      "proxy": {k: sorted(v) for k, v in cr.PROXY_KINDS.items()},
                      "preview": sorted(cr.PREVIEW_KINDS),
                      # Block a step's links go in (geo -> model): "New link" and
                      # "New block" follow it (2026-09-26).
                      "block_of_step": dict(cr.BLOCK_OF_STEP)}}


def asset_usd(project_path: str | Path, name: str) -> dict:
    """The assembled USD of ONE asset, for its "USD" task in the Production tab
    (2026-09-26): its component (steps, versions, state), or its assembly when it is a
    decor, and the assemblies it is used in."""
    from core.tokens_store import load_tokens

    project = Path(project_path)
    tokens = load_tokens(project) or {}
    component = _component_of(project, tokens, name)
    assemblies = list_assemblies(project, [component] if component else [])
    own = next((a for a in assemblies if a["name"] == name), None)
    used_by = [a["name"] for a in assemblies
               if a["name"] != name and any(i.get("component") == name for i in a["instances"])]
    return {"name": name, "type": type_of_name(tokens, name), "component": component,
            "assembly": own, "used_by": used_by}

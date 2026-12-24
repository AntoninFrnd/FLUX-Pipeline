# library.py — what already exists in a project for the USD assembler default view
# (USD_ASSEMBLER_V2 step A2): the assembled assets (product usd/component) and the decors
# (assets of type set, product usd/assembly), with the versions they hold, broken links and
# "used by". Reads layers with Sdf only (no geometry), so a large project lists quickly.

from __future__ import annotations

from pathlib import Path

from core.logger import get_logger
from flux_naming.tokens import names_of_type, type_of_name

from features.usd.component_file import find_component

from .assembly_v2 import SET_TYPE, component_choices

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


def _component_of(project: Path, tokens: dict, name: str) -> dict | None:
    """Library entry of the assembled asset *name*, None when it is not assembled (or is a decor)."""
    from features.usd.asset_component import component_state

    if type_of_name(tokens, name) in (None, SET_TYPE):
        return None
    file = find_component(project, name)
    if file is None:
        return None
    state = component_state(project, name)
    versions = state.versions if state is not None else {}
    waiting = state.waiting if state is not None else ["unreadable: publier un departement refait ce fichier"]
    return {
        "name": name, "type": type_of_name(tokens, name), "tokens": _tokens_of(tokens, name),
        "state": "waiting" if waiting else "ok",
        "departments": [{"department": department, "version": version} for department, version in versions.items()],
        "waiting": waiting,
        "variant_sets": component_choices(project, name),
        "dir": str(file.parent), "live": str(file),
        "used_by": [],
    }


def list_components(project_path: str | Path) -> list[dict]:
    """Assembled assets of the project.

    A decor (an asset of type set, its USD is an assembly) is listed by list_assemblies."""
    from core.tokens_store import load_tokens

    project = Path(project_path)
    tokens = load_tokens(project) or {}
    out = [_component_of(project, tokens, name) for name in sorted(tokens.get("name", {}))]
    return [c for c in out if c is not None]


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
                    "component": components.get(target),
                    "broken": not target.exists(),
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
    comp_files = {Path(c["live"]).resolve(): c["name"] for c in (components or [])}
    out: list[dict] = []
    for name in names_of_type(tokens, SET_TYPE):
        entry = av.current_entry(project, name)
        if entry is None:
            continue
        parent, base = av.assembly_dir(project, name), av.assembly_base(project, name)
        contents = entry.parent / f"{base}_contents{av.ASSEMBLY_EXT}"
        layer = Sdf.Layer.OpenAsAnonymous(str(contents)) if contents.is_file() else None
        instances = _instances(layer, contents, comp_files) if layer is not None else []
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
    """{"components", "assemblies", "token_keys"} with components' ``used_by``."""
    components = list_components(project_path)
    assemblies = list_assemblies(project_path, components)
    by_name = {c["name"]: c for c in components}
    for asm in assemblies:
        for inst in asm["instances"]:
            comp = by_name.get(inst["component"] or "")
            if comp is not None and asm["name"] not in comp["used_by"]:
                comp["used_by"].append(asm["name"])
    return {"components": components, "assemblies": assemblies,
            # Token categories the UI can sort / filter by (retake 03).
            "token_keys": token_keys(components + assemblies)}


def asset_usd(project_path: str | Path, name: str) -> dict:
    """The assembled USD of ONE asset, for its "USD" task in the Production tab
    (2026-09-26): its component (departments, state), or its assembly when it is a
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

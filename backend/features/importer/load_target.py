# load_target.py — what "Ouvrir dans Maya / Houdini" loads for a USD file (ADR 0019 point 5, layout ADR 0097).
#
# An artist opens what the pipeline really loads: the asset (component), the decor
# (assembly), or the shot stage, not one step layer. The step layer stays available as
# a second choice ("couche seule").

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.logger import get_logger

log = get_logger("importer.load_target")

USD_EXTS = (".usd", ".usda", ".usdc", ".usdz")
# Generated USD product -> what it is for the artist (layout / light products are layers).
_WHAT_OF_PRODUCT = {"component": "asset", "assembly": "decor", "stage": "shot"}


def _rel(project: Path, path: Path) -> str:
    return path.resolve().relative_to(project.resolve()).as_posix()


def _publish_base(path: Path) -> tuple[str, str | None]:
    """(publish base, vNNN or None) of a published file of a ``{variant}/{vNNN|last}/`` folder:
    ``last/<base>_last.usda`` -> (base, None), ``v003/<base>_v003.usda``, ``v003/<base>.usda``
    or the layer ``v003/<base>_model.usda`` -> (base, v003). ("", None) for any other name."""
    from core.publish_store.last_pointer import parse_published_name
    from flux_naming.naming import get_base_name, parse_filename, parse_version

    stem, _ext, _role = parse_published_name(path.name)
    base = get_base_name(stem.removesuffix(".proxy"))
    if not parse_filename(base):
        base = base.rpartition("_")[0]          # a layer of a layered publish: <base>_<layer>
        if not parse_filename(base):
            return "", None
    return base, path.parent.name if parse_version(path.parent.name) is not None else None


def _component_version_for(project: Path, name: str, base: str, version: str) -> str | None:
    """Most recent component version of *name* that composes publish *base* at *version*."""
    from features.usd_assembler import component_auto as ca

    parent, cbase = ca.component_dir(project, name), ca.component_base(project, name)
    for cver in reversed(ca.component_versions(parent, cbase)):
        signature = ca._json_field(ca._entry_flux(ca._version_entry(parent, cbase, cver)), "signature")
        recipe = {f["id"]: f for f in (signature.get("recipe") or {}).get("files", [])}
        if any((recipe.get(fid) or {}).get("base") == base and f.get("version") == version
               for fid, f in (signature.get("files") or {}).items()):
            return cver
    return None


def load_targets(project_path: str | Path, file: str | Path) -> dict[str, Any]:
    """What to load for *file*.

    {"what": "asset" | "decor" | "shot" | "layer" | "file",
     "targets": [{"label", "rel_path", "primary", "what"}]} (primary first). A step
    publish gets the entity it belongs to first, then itself ("Couche seule").
    """
    from features.importer.library_import import product_of_file
    from features.usd_assembler import component_auto as ca
    from features.usd_assembler import shot_stage as ss
    from features.usd_export.departments import contribution
    from flux_naming.naming import parse_filename

    project = Path(project_path)
    path = Path(file)
    if not path.is_absolute():
        path = project / path
    self_target = {"label": "Couche seule", "rel_path": _rel(project, path), "primary": False, "what": "layer"}
    alone = {"what": "file", "targets": [{**self_target, "label": path.name, "primary": True, "what": "file"}]}
    if path.suffix.lower() not in USD_EXTS:
        return alone

    # 1. a component / decor / shot stage is already what the pipeline loads.
    product = product_of_file(project, path)
    what = _WHAT_OF_PRODUCT.get((product or {}).get("product", ""))
    if what:
        label = f"Shot {product['seq']} {product['shot']}" if what == "shot" else path.name
        return {"what": what, "targets": [{**self_target, "label": label, "primary": True, "what": what}]}

    base, version = _publish_base(path)
    contrib = contribution(base) if base else None
    target = None
    # 2. an asset step publish -> the asset (the component version that uses it, when it is a vNNN).
    if contrib and contrib["kind"] == "asset":
        name = contrib["name"]
        last = ca.component_last(project, name)
        if last is not None:
            target = {"label": f"Asset {name} (last)", "rel_path": _rel(project, last), "what": "asset"}
            cver = _component_version_for(project, name, base, version) if version else None
            if cver:
                entry = ca._version_entry(ca.component_dir(project, name), ca.component_base(project, name), cver)
                target.update(label=f"Asset {name} {cver} (avec {contrib['step']} {version})",
                              rel_path=_rel(project, entry))
    # 3. a shot step publish -> the shot stage.
    elif contrib and contrib["kind"] == "shot":
        parsed = parse_filename(base)
        last = ss.last_file(project, parsed["seq"], parsed["shot"])
        if last.is_file():
            target = {"label": f"Shot {parsed['seq']} {parsed['shot']} (last)", "rel_path": _rel(project, last),
                      "what": "shot"}
    if target is None:
        return alone
    return {"what": "layer", "targets": [{**target, "primary": True}, self_target]}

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


def _publish_base(path: Path) -> str:
    """The publish base of a published file of a ``{variant}/{vNNN|live}/`` folder:
    ``live/<base>_live.usda``, ``v003/<base>_v003.usda``, ``v003/<base>.usda`` or the layer
    ``v003/<base>_model.usda``. "" for any other name."""
    from core.publish_store.live_pointer import parse_published_name
    from flux_naming.naming import get_base_name, parse_filename

    stem, _ext, _role = parse_published_name(path.name)
    base = get_base_name(stem.removesuffix(".proxy"))
    if parse_filename(base):
        return base
    base = base.rpartition("_")[0]          # a layer of a layered publish: <base>_<layer>
    return base if parse_filename(base) else ""


def load_targets(project_path: str | Path, file: str | Path) -> dict[str, Any]:
    """What to load for *file*.

    {"what": "asset" | "decor" | "shot" | "layer" | "file",
     "targets": [{"label", "rel_path", "primary", "what"}]} (primary first). A step
    publish gets the entity it belongs to first, then itself ("Couche seule").
    """
    from features.importer.library_import import product_of_file
    from features.usd_assembler import shot_stage as ss
    from features.usd.component_file import find_component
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

    base = _publish_base(path)
    contrib = contribution(base) if base else None
    target = None
    # 2. an asset step publish -> the assembled asset.
    if contrib and contrib["kind"] == "asset":
        name = contrib["name"]
        component = find_component(project, name)
        if component is not None:
            target = {"label": f"Asset {name} (live)", "rel_path": _rel(project, component), "what": "asset"}
    # 3. a shot step publish -> the shot stage.
    elif contrib and contrib["kind"] == "shot":
        parsed = parse_filename(base)
        live = ss.live_file(project, parsed["seq"], parsed["shot"])
        if live.is_file():
            target = {"label": f"Shot {parsed['seq']} {parsed['shot']} (live)", "rel_path": _rel(project, live),
                      "what": "shot"}
    if target is None:
        return alone
    return {"what": "layer", "targets": [{**target, "primary": True}, self_target]}

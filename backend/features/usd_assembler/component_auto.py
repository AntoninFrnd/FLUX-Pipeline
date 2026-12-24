# component_auto.py — the USD asset (component) of an asset name (ADR 0018 location,
# ADR 0019 department layers, ADR 0023 manual creation + files with targets,
# ADR 0097 point 3 product layout).
#
# A component is created by hand (create_component) from the steps the artist picks;
# its recipe (component_recipe.py) lists any number of files per step. A publish never
# creates a component: it only re-composes one that exists.
# Output, a generated product of the asset (base = {project}_{type}_{name}_component):
#   assets/{type}/{name}/usd/component/vNNN/<base>_vNNN.usda   entry: defaultPrim, kind=component,
#                                                               assetInfo, payload, recipe in customLayerData
#   .../vNNN/<base>_payload.usda      def /<name>, sublayers the department layers strong -> weak
#                                     (anim > rig > look > model) and the links composed as
#                                     "sublayer" (ADR 0024)
#   .../vNNN/<base>_<dept>.usda       over /<name>, one variantSet per FILE ("on" = its
#                                     contribution, "off" = nothing), so several files of a
#                                     step are active at once and each toggles on its own;
#                                     links that are choices of their block share the block's
#                                     variantSet (one choice at a time, ADR 0024)
#   .../live/<base>_live.usda         pointer layer to the current vNNN entry (ADR 0017)
# Paths are relative (ADR 0025). The importer only changes variant selections on its own
# stage: its choices never modify the component.

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from core.logger import get_logger
from core.project_setup import is_project_root
from flux_naming import layout
from flux_naming.constants import LIVE_LABEL, PRODUCT_COMPONENT
from flux_naming.naming import build_product_filename, get_base_name, is_version_label, parse_filename, project_token

from . import component_recipe as cr
from .resolve.base import ResolveError
from .resolve.flux_resolver import FluxResolver
from .structure.naming import sanitize_token

log = get_logger("usd_assembler.component_auto")

COMPONENT_EXT = ".usda"
USD_EXTS = (".usd", ".usda", ".usdc")
ON, OFF = "on", "off"
# Asset type whose USD is an assembly (a decor), never a component (ADR 0097 point 3).
SET_TYPE = "set"
# Department layer strength (ADR 0019 AYON order) for steps outside ASSET_DEPARTMENTS.
_UNKNOWN_STRENGTH = 150
_ANIM_STEP, _ANIM_STRENGTH = "anim", 400   # preview clips bind over the rig


def _rel(path: Path, start: Path) -> str:
    """*path* relative to *start* (forward slashes); absolute posix across drives."""
    try:
        return os.path.relpath(str(path), str(start)).replace(os.sep, "/")
    except ValueError:
        return Path(path).as_posix()


def _plain(value):
    """USD dictionaries (VtDictionary) -> plain nested dicts, for comparisons."""
    if hasattr(value, "keys"):
        return {str(k): _plain(value[k]) for k in value.keys()}
    return value


# ── location ─────────────────────────────────────────────────────────────────

def _entity(project_path: str | Path, name: str) -> dict | None:
    """{project, type, name} of asset *name*, None when *name* has no type token."""
    from core.tokens_store import load_tokens
    from flux_naming.tokens import type_of_name

    project = Path(project_path)
    type_ = type_of_name(load_tokens(project) or {}, name)
    return {"project": project_token(project), "type": type_, "name": name} if type_ else None


def _base(entity: dict) -> str:
    """{project}_{type}_{name}_component: the product's live_pointer base."""
    return get_base_name(build_product_filename(entity, PRODUCT_COMPONENT))


def component_dir(project_path: str | Path, name: str) -> Path | None:
    """``assets/{type}/{name}/usd/component`` (its vNNN/ + live/), None for an unknown asset."""
    entity = _entity(project_path, name)
    return layout.product_dir(Path(project_path), entity, PRODUCT_COMPONENT) if entity else None


def component_base(project_path: str | Path, name: str) -> str | None:
    entity = _entity(project_path, name)
    return _base(entity) if entity else None


def _location(project_path: str | Path, name: str) -> tuple[Path, str] | None:
    entity = _entity(project_path, name)
    if entity is None:
        return None
    return layout.product_dir(Path(project_path), entity, PRODUCT_COMPONENT), _base(entity)


def _version_entry(parent: Path, base: str, version: str) -> Path:
    return parent / version / f"{base}_{version}{COMPONENT_EXT}"


def component_live(project_path: str | Path, name: str) -> Path | None:
    """The live/ pointer layer of the component of *name*, None when it was never created."""
    from core.publish_store import live_pointer as lp

    loc = _location(project_path, name)
    if loc is None:
        return None
    live = lp.live_path(loc[0], loc[1], COMPONENT_EXT)
    return live if live.is_file() else None


def department_layer(step: str) -> tuple[str, int]:
    """(layer name, strength) of an asset step token."""
    from features.usd_export.departments import ASSET_DEPARTMENTS, DEPARTMENT_ORDER

    if step == _ANIM_STEP:
        return _ANIM_STEP, _ANIM_STRENGTH
    dept = ASSET_DEPARTMENTS.get(step) or sanitize_token(step)
    return dept, DEPARTMENT_ORDER.get(dept, _UNKNOWN_STRENGTH)


def available_steps(project_path: str | Path) -> list[str]:
    from core.tokens_store import load_tokens

    return cr.asset_steps(load_tokens(Path(project_path)) or {})


# ── current version / recipe ─────────────────────────────────────────────────

def _open_entry(entry: Path):
    """The entry layer, or None when pxr cannot read it (empty or half-written file,
    OneDrive placeholder not downloaded yet, file locked by the sync)."""
    from pxr import Sdf

    try:
        return Sdf.Layer.OpenAsAnonymous(str(entry))
    except Exception as exc:                      # pxr raises Tf.ErrorException
        log.warning("Component entry unreadable %s: %s", entry, str(exc).strip()[:300])
        return None


def component_versions(parent: Path, base: str) -> list[str]:
    """vNNN labels whose entry file exists, ascending."""
    from core.publish_store.publish_layout import version_dirs

    return [d.name for _, d in version_dirs(parent) if _version_entry(parent, base, d.name).is_file()]


def unreadable_versions(parent: Path, base: str) -> list[str]:
    """Versions whose entry file exists but cannot be read (skipped by latest_entry)."""
    return [v for v in reversed(component_versions(parent, base))
            if _open_entry(_version_entry(parent, base, v)) is None]


def latest_entry(parent: Path, base: str) -> Path | None:
    """Entry of the highest component version that can be read.

    A version whose entry is unreadable (write cut short, OneDrive file not synced)
    is skipped with a warning instead of breaking the component: the previous one wins.
    """
    for v in reversed(component_versions(parent, base)):
        entry = _version_entry(parent, base, v)
        if _open_entry(entry) is not None:
            return entry
    return None


def _entry_flux(entry: Path | None) -> dict:
    if entry is None:
        return {}
    layer = _open_entry(entry)
    flux = dict(layer.customLayerData).get("flux", {}) if layer is not None else {}
    return _plain(flux) if flux else {}


def _json_field(flux: dict, key: str) -> dict:
    raw = flux.get(key)
    if not raw:
        return {}
    try:
        return json.loads(raw) if isinstance(raw, str) else dict(raw)
    except (TypeError, ValueError):
        return {}


def entry_signature(entry: Path | None) -> dict:
    """Files as composed in a component version: {id: {"path", "prim", "version"}}."""
    return _json_field(_entry_flux(entry), "signature").get("files", {})


def entry_variant_sets(entry: Path | None) -> dict[str, list[str]]:
    """{variant set: [variants]} a component version offers (ADR 0019 + 0023)."""
    return {k: list(v) for k, v in _json_field(_entry_flux(entry), "variant_sets").items()}


def exists(project_path: str | Path, name: str) -> bool:
    loc = _location(project_path, name)
    return loc is not None and latest_entry(*loc) is not None


def _recipe_of(entry: Path, available: list[str]) -> dict:
    """Recipe stored in a component entry; steps removed from the project tokens are
    dropped, never invented."""
    recipe = _json_field(_entry_flux(entry), "recipe")
    recipe = {**recipe, "steps": [s for s in recipe.get("steps") or [] if s in available],
              "files": [f for f in recipe.get("files") or [] if f.get("step") in available]}
    return cr.normalize(_drop_dangling(recipe), available)


def current_recipe(project_path: str | Path, name: str) -> dict | None:
    """Recipe of the latest component version (None when the component does not exist)."""
    loc = _location(project_path, name)
    entry = latest_entry(*loc) if loc is not None else None
    if entry is None:
        return None
    return _recipe_of(entry, available_steps(project_path))


def _drop_dangling(recipe: dict) -> dict:
    ids = {f["id"] for f in recipe["files"]}
    for f in recipe["files"]:
        for field in ("targets", "proxy_of", "depends"):
            f[field] = [t for t in f.get(field) or [] if t in ids]
    return recipe


# ── resolution ───────────────────────────────────────────────────────────────

def _project_file(project: Path, path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else project / p


def _skeleton_path(path: Path, root: str) -> str:
    """Path of the first Skeleton under /<root> in *path*, relative to it ("" if none)."""
    try:
        from pxr import Usd, UsdSkel

        stage = Usd.Stage.Open(str(path), Usd.Stage.LoadNone)
        for prim in stage.TraverseAll() if stage is not None else []:
            if prim.IsA(UsdSkel.Skeleton):
                parts = prim.GetPath().pathString.strip("/").split("/")
                if parts and (not root or parts[0] == root):
                    return "/".join(parts[1:])
    except Exception as exc:        # noqa: BLE001 - no skeleton = bind on the asset root
        log.info("skeleton of %s unreadable: %s", path, exc)
    return ""


def _has_prim(path: Path, prim: str) -> bool:
    try:
        from pxr import Usd

        stage = Usd.Stage.Open(str(path), Usd.Stage.LoadNone)
        return bool(stage is not None and stage.GetPrimAtPath(prim))
    except Exception:           # noqa: BLE001
        return False


def resolve_files(project_path: str | Path, name: str, recipe: dict) -> tuple[dict[str, dict], list[str]]:
    """{id: {"path": Path, "prim", "version", "skeleton"}} for every file found on disk.

    A publish following its latest version that is missing is skipped with a warning;
    a frozen vNNN that no longer resolves raises ResolveError."""
    from features.usd.publish_hooks import usable_proxy

    project = Path(project_path)
    resolver = FluxResolver(project)
    proxied = {t for f in recipe["files"] for t in f["proxy_of"]}
    out: dict[str, dict] = {}
    warnings: list[str] = []
    for f in recipe["files"]:
        if f["source"] == "publish":
            try:
                hit = resolver.resolve_root(name, f["step"], f["version"], task=f["task"],
                                            variant=f["variant"], base_name=f["base"])
            except ResolveError:
                if f["version"] != "latest":
                    raise
                warnings.append(f"{f['label']} : aucun publish trouve, ignore")
                continue
            path = Path(hit.path)
            # A proxy layer (purpose=proxy) sublayers its source: it wins, unless a file
            # of the component is declared as this one's proxy (ADR 0023 point 5).
            if f["id"] not in proxied:
                path = usable_proxy(path) or path
            out[f["id"]] = {"path": path, "prim": (f["prim"] or hit.default_prim).strip("/"),
                            "version": hit.version}
        else:
            path = _project_file(project, f["path"])
            if not path.is_file():
                warnings.append(f"{f['label']} : fichier introuvable ({f['path']})")
                continue
            prim = f["prim"]
            if not prim and f["format"] in cr.USD_FORMATS:
                from .resolve.flux_resolver import _default_prim

                prim = _default_prim(path)
            out[f["id"]] = {"path": path, "prim": prim.strip("/"), "version": ""}
        if f["kind"] == "rig" and f["format"] in cr.USD_FORMATS:
            out[f["id"]]["skeleton"] = _skeleton_path(out[f["id"]]["path"], out[f["id"]]["prim"])
    return out, warnings


def proposed_files(project_path: str | Path, name: str, recipe: dict,
                   steps: list[str] | None = None) -> list[dict]:
    """Published bases of *steps* (default: the component's) not yet in its recipe:
    ``[{"step", "base", "task", "variant", "version", "format", "kind"[, "path"]}]``.

    USD publishes are linked as publishes (latest followed); other formats (abc, fbx...)
    carry a "path" to their live/ file and are linked as files (ADR 0023 point 3)."""
    resolver = FluxResolver(project_path)
    used = {(f["step"], f.get("base")) for f in recipe["files"] if f["source"] == "publish"}
    used_paths = {str(f.get("path") or "").replace("\\", "/").lower() for f in recipe["files"]
                  if f["source"] != "publish"}
    out = []
    for step in recipe["steps"] if steps is None else steps:
        for pub in resolver.list_publish_bases(name, step):
            if (step, pub["base"]) in used:
                continue
            try:
                hit = resolver.resolve_root(name, step, "latest", task=pub["task"],
                                            variant=pub["variant"], base_name=pub["base"])
            except ResolveError:
                continue
            out.append({"step": step, "base": pub["base"], "task": pub["task"],
                        "variant": pub["variant"], "version": hit.version,
                        "format": cr.format_of(str(hit.path)), "kind": cr.default_kind(step)})
        for pub in resolver.list_file_publishes(name, step):
            if pub["path"].lower() in used_paths:
                continue
            out.append({"step": step, "base": pub["base"], "task": pub["task"],
                        "variant": pub["variant"], "version": pub["version"], "format": pub["ext"],
                        "kind": cr.default_kind(step), "path": pub["path"]})
    return out


# ── authoring ────────────────────────────────────────────────────────────────

def _stage_metadata(root_path: Path) -> dict:
    from pxr import Sdf

    layer = Sdf.Layer.FindOrOpen(str(root_path))
    if layer is None:
        return {}
    meta = {}
    for key in ("metersPerUnit", "upAxis"):
        if layer.pseudoRoot.HasInfo(key):
            meta[key] = layer.pseudoRoot.GetInfo(key)
        else:
            for sub in layer.subLayerPaths:          # a publish root sublayers its layers
                sub_layer = Sdf.Layer.FindOrOpenRelativeToLayer(layer, sub)
                if sub_layer is not None and sub_layer.pseudoRoot.HasInfo(key):
                    meta[key] = sub_layer.pseudoRoot.GetInfo(key)
                    break
    return meta


def _def(parent, name: str):
    """Existing child spec or a new typeless ``def`` (a def keeps the branch traversable
    even when the file that defines its parents is off)."""
    from pxr import Sdf

    return parent.nameChildren.get(name) or Sdf.PrimSpec(parent, name, Sdf.SpecifierDef)


def _over_path(root, rel: str):
    from pxr import Sdf

    spec = root
    for part in [p for p in rel.split("/") if p]:
        spec = spec.nameChildren.get(part) or Sdf.PrimSpec(spec, part, Sdf.SpecifierOver)
    return spec


def _reference(rel: str, prim: str):
    from pxr import Sdf

    return Sdf.Reference(rel, Sdf.Path(prim)) if prim else Sdf.Reference(rel)


def _add_arc(spec, f: dict, rel: str, prim: str) -> None:
    """Reference (default) or payload of *rel* on *spec*, after the arcs already there
    (several links may fill the same variant)."""
    from pxr import Sdf

    if f.get("arc") == "payload":
        item = Sdf.Payload(rel, Sdf.Path(prim)) if prim else Sdf.Payload(rel)
        spec.payloadList.prependedItems = [*spec.payloadList.prependedItems, item]
    else:
        spec.referenceList.prependedItems = [*spec.referenceList.prependedItems, _reference(rel, prim)]


def _author_on(on, token: str, f: dict, res: dict, folder: Path, resolved: dict, by_id: dict) -> None:
    """What the "on" variant of file *f* contributes to /<token>."""
    from pxr import Sdf

    rel = _rel(res["path"], folder)
    root_prim = f"/{res['prim']}" if res["prim"] else ""
    if f.get("proxy") or f["proxy_of"]:
        # A linked proxy lives in /<name>/geo/proxy/<id> (where the importers hide proxies
        # in "Geo complete"), purpose=proxy. A FLUX publish brings its render meshes.
        item = _def(_def(_def(on, "geo"), "proxy"), f["id"])
        render = f"{root_prim}/geo/render" if root_prim else ""
        use = render if render and f["format"] in cr.USD_FORMATS and _has_prim(res["path"], render) else root_prim
        _add_arc(item, f, rel, use)
        purpose = Sdf.AttributeSpec(item, "purpose", Sdf.ValueTypeNames.Token, Sdf.VariabilityUniform)
        purpose.default = "proxy"
        return
    if f["kind"] == "animation":
        anim_rel = f"{root_prim}/skel/Anim" if root_prim else ""
        use = anim_rel if anim_rel and f["format"] in cr.USD_FORMATS and _has_prim(res["path"], anim_rel) else root_prim
        item = _def(_def(on, "anims"), f["id"])
        _add_arc(item, f, rel, use)
        # Bound on the skeleton of each TARGET rig only: never on the other rigs.
        for rig in f["targets"]:
            skel = (resolved.get(rig) or {}).get("skeleton", "")
            spec = _over_path(on, skel) if skel else on
            spec.SetInfo("apiSchemas", Sdf.TokenListOp.Create(prependedItems=["SkelBindingAPI"]))
            rel_spec = spec.relationships.get("skel:animationSource") or \
                Sdf.RelationshipSpec(spec, "skel:animationSource", False)
            rel_spec.targetPathList.explicitItems = [Sdf.Path(f"/{token}/anims/{f['id']}")]
        return
    if f["kind"] == "shader" and f["format"] in IMAGE_FORMATS:
        # A texture in the look block: FLUX makes the material itself (2026-09-26,
        # UTAH feathers): one UsdPreviewSurface reading it, bound on the file's targets.
        _author_texture_material(on, token, f, rel, resolved, by_id)
        return
    if res["prim"] and res["prim"] != token:
        # A file whose root is not the asset (a manual file): it lands in its own child,
        # never over /<name> (that would retype the asset root).
        where = _CHILD_OF_KIND.get(f["kind"], ())
        spec = on
        for part in where:
            spec = _def(spec, part)
        spec = _def(spec, f["id"])
        _add_arc(spec, f, rel, root_prim)
        return
    _add_arc(on, f, rel, root_prim)


IMAGE_FORMATS = frozenset({"tx", "png", "jpg", "jpeg", "exr", "tif", "tiff", "tga", "hdr", "rat"})

# FLUX map token -> (UsdPreviewSurface input, texture output, input type, raw data?)
_MAP_INPUTS: dict[str, tuple[str, str, str, bool]] = {
    "bcol": ("diffuseColor", "rgb", "color3f", False),
    "rough": ("roughness", "r", "float", True),
    "metal": ("metallic", "r", "float", True),
    "spec": ("specularColor", "rgb", "color3f", False),
    "norm": ("normal", "rgb", "normal3f", True),
    "opacity": ("opacity", "r", "float", True),
    "emiss": ("emissiveColor", "rgb", "color3f", False),
    "disp": ("displacement", "r", "float", True),
    "ao": ("occlusion", "r", "float", True),
}


def texture_map_input(file_name: str) -> tuple[str, str, str, bool]:
    """Preview surface input a texture feeds, from its map token: the task slot of a
    FLUX name (texture_publish), else the file name itself (bcol when unknown: a lone
    texture is its color)."""
    from dcc.texture_publish import canonical_map_token

    name = re.sub(r"\.(1\d{3}|<UDIM>)(?=\.)", "", Path(file_name).name)   # UDIM tile / pattern
    parsed = parse_filename(name)
    token = canonical_map_token(parsed["task"] if parsed else name, whole_name=bool(parsed))
    return _MAP_INPUTS.get(token or "", _MAP_INPUTS["bcol"])


def _target_path(token: str, target_id: str, resolved: dict, by_id: dict) -> str:
    """Where a linked file lands under /<token> (see _author_on)."""
    tf = by_id.get(target_id) or {}
    tres = resolved.get(target_id) or {}
    kind = tf.get("kind", "")
    if tres.get("prim") and tres["prim"] != token:
        return "/".join([f"/{token}", *_CHILD_OF_KIND.get(kind, ()), target_id])
    return {"geometry": f"/{token}/geo", "groom": f"/{token}/groom"}.get(kind, f"/{token}")


def _author_texture_material(on, token: str, f: dict, rel: str, resolved: dict, by_id: dict) -> None:
    from pxr import Sdf

    tex_path = re.sub(r"\.1\d{3}\.", ".<UDIM>.", rel)          # UDIM tiles
    inp, out, typ, raw = texture_map_input(rel)
    mat_path = f"/{token}/mtl/{f['id']}"
    mat = _def(_def(on, "mtl"), f["id"])
    mat.typeName = "Material"

    def shader(name: str, shader_id: str):
        spec = _def(mat, name)
        spec.typeName = "Shader"
        a = Sdf.AttributeSpec(spec, "info:id", Sdf.ValueTypeNames.Token, Sdf.VariabilityUniform)
        a.default = shader_id
        return spec

    def attr(spec, name: str, vtype, value=None, connect: str = ""):
        a = Sdf.AttributeSpec(spec, name, vtype)
        if value is not None:
            a.default = value
        if connect:
            a.connectionPathList.explicitItems = [Sdf.Path(connect)]
        return a

    st = shader("st", "UsdPrimvarReader_float2")
    attr(st, "inputs:varname", Sdf.ValueTypeNames.String, "st")
    attr(st, "outputs:result", Sdf.ValueTypeNames.Float2)
    tex = shader("tex", "UsdUVTexture")
    attr(tex, "inputs:file", Sdf.ValueTypeNames.Asset, Sdf.AssetPath(tex_path))
    attr(tex, "inputs:sourceColorSpace", Sdf.ValueTypeNames.Token, "raw" if raw else "sRGB")
    attr(tex, "inputs:st", Sdf.ValueTypeNames.Float2, connect=f"{mat_path}/st.outputs:result")
    out_type = Sdf.ValueTypeNames.Float3 if out == "rgb" else Sdf.ValueTypeNames.Float
    attr(tex, f"outputs:{out}", out_type)
    if inp == "normal":
        attr(tex, "inputs:scale", Sdf.ValueTypeNames.Float4, (2.0, 2.0, 2.0, 1.0))
        attr(tex, "inputs:bias", Sdf.ValueTypeNames.Float4, (-1.0, -1.0, -1.0, 0.0))
    surf = shader("surface", "UsdPreviewSurface")
    vtype = {"color3f": Sdf.ValueTypeNames.Color3f, "normal3f": Sdf.ValueTypeNames.Normal3f}.get(
        typ, Sdf.ValueTypeNames.Float)
    attr(surf, f"inputs:{inp}", vtype, connect=f"{mat_path}/tex.outputs:{out}")
    attr(surf, "outputs:surface", Sdf.ValueTypeNames.Token)
    attr(mat, "outputs:surface", Sdf.ValueTypeNames.Token, connect=f"{mat_path}/surface.outputs:surface")

    # Bound on each target (a binding on a parent prim reaches the curves / meshes a
    # groom procedural or a geometry file brings below it).
    for target in f.get("targets") or []:
        path = _target_path(token, target, resolved, by_id)
        spec = _over_path(on, "/".join(path.split("/")[2:])) if path.count("/") > 1 else on
        spec.SetInfo("apiSchemas", Sdf.TokenListOp.Create(prependedItems=["MaterialBindingAPI"]))
        rel_spec = spec.relationships.get("material:binding") or \
            Sdf.RelationshipSpec(spec, "material:binding", False)
        rel_spec.targetPathList.explicitItems = [Sdf.Path(mat_path)]


# Where a file with its own root prim lands under /<name> (Solaris component layout).
_CHILD_OF_KIND: dict[str, tuple[str, ...]] = {
    "geometry": ("geo", "render"), "groom": ("groom",), "shader": ("mtl",),
}


def _author_department(folder: Path, base: str, token: str, dept: str, files: list[dict],
                       resolved: dict, effective: dict[str, bool], by_id: dict,
                       selected: dict[str, str]) -> Path:
    from pxr import Sdf

    path = folder / f"{base}_{dept}{COMPONENT_EXT}"
    layer = Sdf.Layer.CreateNew(str(path))
    root = Sdf.PrimSpec(layer, token, Sdf.SpecifierOver)
    names = []
    for f in files:
        res = resolved.get(f["id"])
        if res is None:
            continue
        if f.get("choice"):
            # One choice of its block's variantSet: the block's selected choice wins.
            block = f["block"]
            vset = root.variantSets.get(block) or Sdf.VariantSetSpec(root, block)
            var = vset.variants.get(f["choice"]) or Sdf.VariantSpec(vset, f["choice"])
            _author_on(var.primSpec, token, f, res, folder, resolved, by_id)
            root.variantSelections[block] = selected[block]
            if block not in names:
                names.append(block)
            continue
        vset = Sdf.VariantSetSpec(root, f["id"])
        Sdf.VariantSpec(vset, OFF)
        _author_on(Sdf.VariantSpec(vset, ON).primSpec, token, f, res, folder, resolved, by_id)
        root.variantSelections[f["id"]] = ON if effective.get(f["id"]) else OFF
        names.append(f["id"])
    root.variantSetNameList.prependedItems = names
    layer.defaultPrim = token
    layer.Save()
    return path


def _selected_choices(recipe: dict, resolved: dict) -> dict[str, str]:
    """{block: selected choice} for the blocks with at least one choice link found."""
    out: dict[str, str] = {}
    for b in recipe.get("blocks") or []:
        found = [f["choice"] for f in recipe["files"]
                 if f["block"] == b["name"] and f.get("choice") and f["id"] in resolved]
        if found:
            out[b["name"]] = b["choice"] if b["choice"] in found else found[0]
    return out


def _signature(recipe: dict, resolved: dict, ref_folder: Path) -> dict:
    return {"recipe": recipe,
            "files": {fid: {"path": _rel(r["path"], ref_folder), "prim": r["prim"], "version": r["version"]}
                      for fid, r in sorted(resolved.items())}}


def _author(folder: Path, base: str, name: str, token: str, version: str, recipe: dict,
            resolved: dict, signature: dict) -> tuple[Path, dict[str, list[str]]]:
    """Write entry + payload + department layers into the (reserved, empty) version *folder*."""
    from pxr import Sdf

    folder.mkdir(parents=True, exist_ok=True)
    by_id = {f["id"]: f for f in recipe["files"]}
    effective = cr.effective(recipe)
    meta: dict = {}
    for f in recipe["files"]:
        res = resolved.get(f["id"])
        if res and f["kind"] == "geometry" and f["format"] in cr.USD_FORMATS:
            meta = _stage_metadata(res["path"])
            break

    by_step: dict[str, list[dict]] = {}
    for f in recipe["files"]:
        by_step.setdefault(f["step"], []).append(f)
    selected = _selected_choices(recipe, resolved)
    layers: list[tuple[int, int, str]] = []      # (strength, 0 layer / 1 sublayer link, path)
    for step in recipe["steps"]:
        dept, strength = department_layer(step)
        files = [f for f in by_step.get(step, []) if f["id"] in resolved]
        # A "sublayer" link joins the payload's layer stack, right under its step layer.
        for f in files:
            if f.get("arc") == "sublayer":
                layers.append((strength, 1, _rel(resolved[f["id"]]["path"], folder)))
        files = [f for f in files if f.get("arc") != "sublayer"]
        if files:
            path = _author_department(folder, base, token, dept, files, resolved, effective, by_id, selected)
            layers.append((strength, 0, f"./{path.name}"))
    layers.sort(key=lambda sl: (-sl[0], sl[1]))

    payload_path = folder / f"{base}_payload{COMPONENT_EXT}"
    payload = Sdf.Layer.CreateNew(str(payload_path))
    Sdf.PrimSpec(payload, token, Sdf.SpecifierDef)       # typeless: department types come through
    payload.subLayerPaths[:] = [p for _, _, p in layers]
    payload.defaultPrim = token
    for key, value in meta.items():
        payload.pseudoRoot.SetInfo(key, value)
    payload.Save()

    variant_sets: dict[str, list[str]] = {f["id"]: [OFF, ON] for f in recipe["files"]
                                          if f["id"] in resolved and cr.toggled(f)}
    for block in selected:
        variant_sets[block] = [c for c in cr.choice_names(recipe["files"], block)
                               if any(f["id"] in resolved and f.get("choice") == c
                                      for f in recipe["files"] if f["block"] == block)]
    # Look publishes with assign variants (ADR 0035): their variantSet "assign" composes
    # on /<name> once the file is on; listed so the Library / decors / FLUX Import can
    # pick one without loading the payload.
    assign = _assign_of_files(recipe, resolved)
    if assign:
        variant_sets[ASSIGN_SET] = sorted({v for info in assign.values() for v in info["variants"]})
    entry_path = folder / f"{base}_{version}{COMPONENT_EXT}"
    entry = Sdf.Layer.CreateNew(str(entry_path))
    root = Sdf.PrimSpec(entry, token, Sdf.SpecifierDef)
    root.kind = "component"
    root.assetInfo = {"name": name, "version": version,
                      "identifier": Sdf.AssetPath(f"./{entry_path.name}")}
    root.payloadList.prependedItems = [Sdf.Payload(f"./{payload_path.name}")]
    # Bound drawable while the payload is unloaded (USD strategy R2).
    from .extents import author_extents_hint, compute_extents_hint

    author_extents_hint(root, compute_extents_hint(payload_path))
    entry.defaultPrim = token
    for key, value in meta.items():
        entry.pseudoRoot.SetInfo(key, value)
    # JSON strings: USD dictionaries reject untyped / empty lists.
    entry.customLayerData = {"flux": {
        "component": name, "version": version,
        "recipe": json.dumps(recipe, sort_keys=True),
        "signature": json.dumps(signature, sort_keys=True),
        "variant_sets": json.dumps(variant_sets, sort_keys=True),
        "assign": json.dumps(assign, sort_keys=True),
    }}
    entry.Save()
    return entry_path, variant_sets


ASSIGN_SET = "assign"      # features.usd_export.look_export.ASSIGN_SET (ADR 0035)


def _assign_of_files(recipe: dict, resolved: dict) -> dict[str, dict]:
    """{file id: {"variants", "default"}} of the look publishes with assign variants."""
    out: dict[str, dict] = {}
    for f in recipe["files"]:
        res = resolved.get(f["id"])
        if not res or f["kind"] != "shader" or f["format"] not in cr.USD_FORMATS:
            continue
        from features.usd_export.look_export import assign_info

        info = assign_info(res["path"])
        if info.get("variants"):
            out[f["id"]] = info
    return out


def assign_rows(files: list[dict], assign: dict[str, dict], active: dict[str, bool] | None,
                previous: dict[str, bool] | None) -> tuple[list[dict], dict[str, bool]]:
    """FLUX Import rows of the assign variants (ADR 0035): one per variant, in the look
    section, a variant choice of the "assign" set (the importer selects the checked one).

    One variant checked at a time: the one just checked wins (*previous* = toggles
    before the click), none checked = the look's default. Returns (rows, toggles)."""
    active = dict(active or {})
    previous = previous or {}
    by_id = {f["id"]: f for f in files}
    rows: list[dict] = []
    for fid, info in sorted(assign.items()):
        look = by_id.get(fid)
        if look is None:
            continue
        ids = [f"{fid}@{ASSIGN_SET}:{v}" for v in info["variants"]]
        on = [i for i in ids if active.get(i)]
        if len(on) > 1:
            fresh = [i for i in on if not previous.get(i)]
            keep = fresh[-1] if fresh else on[0]
            on = [keep]
        if not on and not any(i in active for i in ids):
            default = f"{fid}@{ASSIGN_SET}:{info.get('default')}"
            on = [default if default in ids else ids[0]]
        for rid, v in zip(ids, info["variants"]):
            active[rid] = rid in on
            rows.append({"id": rid, "label": look.get("label", fid),
                         "kind": "shader", "assign_of": fid, "step": look["step"],
                         "block": ASSIGN_SET, "choice": v, "variant_set": ASSIGN_SET,
                         "format": look.get("format", ""), "targets": [], "proxy_of": [],
                         "active": rid in on, "greyed": False})
    return rows, active


def _compose(project_path: str | Path, name: str, recipe: dict, *, user: str = "",
             force: bool = False, note: str = "") -> dict | None:
    """Write a new component version from *recipe* (normalized). None when nothing changed."""
    from flux_naming.naming import format_version
    from core.publish_store import live_pointer as lp
    from core.publish_store.publish_layout import (
        discard_rendered_version, reserve_version, sequence_folder,
    )

    loc = _location(project_path, name)
    if loc is None:
        raise ValueError(f"asset inconnu : {name}")
    parent, base = loc
    resolved, warnings = resolve_files(project_path, name, recipe)
    token = sanitize_token(name)
    for f in recipe["files"]:
        res = resolved.get(f["id"])
        if f.get("arc") == "sublayer" and res and res["prim"] and res["prim"] != token:
            # the component payload only composes /<name>: a sublayer elsewhere is invisible
            warnings.append(f"{f['label']} : sublayer dont la racine /{res['prim']} n'est pas /{token}, "
                            "son contenu n'apparait pas dans le component")
    # The version folder is always one level under parent: same relative strings.
    signature = _signature(recipe, resolved, parent / "v000")
    previous = _json_field(_entry_flux(latest_entry(parent, base)), "signature")
    if not force and previous == json.loads(json.dumps(signature, sort_keys=True)):
        return None

    ver = reserve_version(parent, base, COMPONENT_EXT)
    folder = sequence_folder(parent, base, ver)
    version = format_version(ver)
    try:
        entry, variant_sets = _author(folder, base, name, token, version, recipe, resolved, signature)
    except Exception:
        discard_rendered_version(parent, base, COMPONENT_EXT, ver, is_sequence=True)
        raise
    live = lp.write_live(parent, base, COMPONENT_EXT, entry, ver, lp.MODE_LAYER, user=user)
    # Same history as a publish (read by the Folder Manager note panel).
    from core.publish_store.modif_log import append_log

    files = ", ".join(f"{fid} {r['version']}".strip() for fid, r in resolved.items()) or "aucun fichier"
    append_log(parent, base, version, f"{note or 'asset USD'} : {files}", user or "flux")
    log.info("Component %s %s -> %s (%d file(s))", name, version, folder, len(resolved))
    return {"version": version, "folder": folder, "entry": entry, "live": live,
            "files": signature["files"], "variant_sets": variant_sets,
            "warnings": warnings + cr.warnings(recipe)}


def _check_asset(project_path: str | Path, name: str) -> None:
    entity = _entity(project_path, name)
    if entity is None:
        raise ValueError(f"asset inconnu : {name} (pas de token name)")
    if entity["type"] == SET_TYPE:
        raise ValueError(f"{name} est un decor (type {SET_TYPE}, assembly), pas un component")


def create_component(project_path: str | Path, name: str, steps: list[str] | None = None, *,
                     blocks: list[str] | None = None, user: str = "") -> dict:
    """Create the component of asset *name* by hand (ADR 0023): no file yet, empty blocks
    (model / look / rig unless *blocks* says otherwise, ADR 0024)."""
    _check_asset(project_path, name)
    if exists(project_path, name):
        raise ValueError(f"le component {name} existe deja")
    recipe = cr.normalize(cr.empty_recipe(steps or [], blocks), available_steps(project_path))
    return _compose(project_path, name, recipe, user=user, force=True, note="component cree")


def save_component(project_path: str | Path, name: str, recipe: dict, *, user: str = "") -> dict | None:
    """New version from an edited recipe. None when nothing changed."""
    _check_asset(project_path, name)
    if not exists(project_path, name):
        raise ValueError(f"le component {name} n'existe pas : le creer d'abord")
    recipe = cr.normalize(recipe, available_steps(project_path))
    return _compose(project_path, name, recipe, user=user, note="component modifie")


def add_proposed(project_path: str | Path, name: str, steps: list[str] | None = None, *,
                 user: str = "") -> dict | None:
    """"Tout ajouter": every proposed publish joins the component (active).

    *steps* creates the component first when it does not exist yet (the artist's
    explicit choice, ADR 0023). None when nothing changed."""
    if not exists(project_path, name):
        if not steps:
            raise ValueError(f"le component {name} n'existe pas : le creer d'abord")
        create_component(project_path, name, steps, user=user)
    recipe = current_recipe(project_path, name)
    taken = {f["id"] for f in recipe["files"]}
    added: set[str] = set()
    for p in proposed_files(project_path, name, recipe):
        if p.get("path"):
            continue                # non-USD publish: linked by hand only (a file link)
        fid = cr.make_id(f"{p['step']}_{p['variant']}", taken)
        taken.add(fid)
        added.add(fid)
        block = cr.default_block(p["step"])
        if all(b["name"] != block for b in recipe["blocks"]):
            recipe["blocks"].append({"name": block, "choice": ""})
        recipe["files"].append({"id": fid, "label": p["base"], "block": block, "step": p["step"],
                                "kind": p["kind"], "source": "publish", "base": p["base"],
                                "task": p["task"], "variant": p["variant"],
                                "format": p["format"], "version": "latest"})
    # A shader added this way targets the geometry of its name, else all of them
    # (editable afterwards): without a target it would stay greyed. Animations never get
    # a target by themselves.
    for f in recipe["files"]:
        if f["id"] in added and f["kind"] == "shader" and not f.get("targets"):
            f["targets"] = cr.default_targets(f, recipe["files"])
    return save_component(project_path, name, recipe, user=user)


def refresh_component(project_path: str | Path, name: str, *, user: str = "") -> dict | None:
    """Re-compose an EXISTING component from its recipe (latest publishes followed).

    Never creates a component (ADR 0023). None when there is none or nothing changed."""
    entity = _entity(project_path, name)
    if entity is None or entity["type"] == SET_TYPE:
        return None
    recipe = current_recipe(project_path, name)
    if recipe is None:
        log.info("Component %s: none created, publish left alone", name)
        return None
    return _compose(project_path, name, recipe, user=user, note="asset USD mis a jour")


def refresh_from_publish_folder(dest_folder: str | Path, base: str, ext: str, *,
                                user: str = "") -> dict | None:
    """Hook for any publish writer: a USD publish of *base* in an asset {variant} folder
    updates that asset's component when one was created. The project is the first
    parent holding tokens.json. Never raises."""
    if str(ext).lower() not in USD_EXTS:
        return None
    try:
        folder = Path(dest_folder).resolve()
        project = next((p for p in [folder, *folder.parents] if is_project_root(p)), None)
        if project is None:
            return None
        return refresh_from_publish(project, base, user=user)
    except Exception as exc:
        log.warning("Component refresh failed for %s: %s", base, exc)
        return None


def refresh_from_publish(project_path: str | Path, base: str, *, user: str = "") -> dict | None:
    """Hook for a publish of *base* ({project}_{type}_{name}_{step}_{task}_{variant}):
    re-compose the asset's component if it exists and uses that step. Never raises: a
    component failure must not fail the publish that triggered it."""
    from flux_naming.naming import parse_filename

    try:
        parsed = parse_filename(f"{base}{COMPONENT_EXT}")
        if not parsed or parsed["is_shot"]:
            return None
        recipe = current_recipe(project_path, parsed["name"])
        if recipe is None or parsed["step"] not in recipe["steps"]:
            return None
        return refresh_component(project_path, parsed["name"], user=user)
    except Exception as exc:
        log.warning("Component refresh failed for %s: %s", base, exc)
        return None


# ── what the UI / importer read ──────────────────────────────────────────────

def _set_of(f: dict, sets: dict[str, list[str]]) -> str:
    """Variant set the importer drives for *f*: its own (on / off), its block's (choice)
    or none (sublayer: always there)."""
    if f.get("choice"):
        return f["block"] if f["choice"] in sets.get(f["block"], []) else ""
    return f["id"] if cr.toggled(f) and f["id"] in sets else ""


def department_layers(entry: Path) -> list[dict]:
    """Layers of a component version, strong -> weak, as its payload sublayers them:
    one per department (<base>_<dept>.usda) plus the links composed as sublayers.

    FLUX Import can compose them itself, each with its own arc (reference, payload or
    sublayer) instead of the component's (ADR 0032)."""
    from pxr import Sdf

    base = get_base_name(entry.name)
    payload = entry.parent / f"{base}_payload{COMPONENT_EXT}"
    layer = Sdf.Layer.FindOrOpen(str(payload)) if payload.is_file() else None
    if layer is None:
        return []
    out: list[dict] = []
    taken: set[str] = set()
    for sub in layer.subLayerPaths:
        path = Path(sub) if os.path.isabs(sub) else (entry.parent / sub)
        path = Path(os.path.normpath(str(path)))
        stem = path.stem
        own = stem.startswith(base + "_") and path.parent == entry.parent
        dept = stem[len(base) + 1:] if own else stem
        lid = cr.make_id(dept, taken)
        taken.add(lid)
        out.append({"id": lid, "department": dept,
                    "label": dept if own else f"{stem} (sublayer du component)",
                    "path": str(path), "link": not own})
    return out


def component_files(project_path: str | Path, name: str, version: str = LIVE_LABEL,
                    active: dict[str, bool] | None = None,
                    previous: dict[str, bool] | None = None) -> dict:
    """Files of a component version for the importer: recipe entries + variant set,
    greyed state and warnings for the *active* toggles (the importer's own state).

    ``active`` in the answer = the toggles after "one shader per geometry, one
    animation per rig" (*previous* = the toggles before the click, so the file just
    checked wins); the importer writes them back on its toggles."""
    loc = _location(project_path, name)
    if loc is None:
        raise ValueError(f"asset inconnu : {name}")
    parent, base = loc
    if version in ("", LIVE_LABEL, "latest"):
        entry = latest_entry(parent, base)
    elif is_version_label(version) and version != LIVE_LABEL:
        entry = _version_entry(parent, base, version)
        entry = entry if entry.is_file() else None
    else:
        raise ValueError(f"version invalide : {version!r}")
    if entry is None:
        raise ValueError(f"component {name} {version} introuvable")
    flux = _entry_flux(entry)
    recipe = _json_field(flux, "recipe")
    recipe = cr.normalize(_drop_dangling({**recipe, "files": recipe.get("files") or []}),
                          recipe.get("steps") or [])
    sets = entry_variant_sets(entry)
    rows, toggles = assign_rows(recipe["files"], _json_field(flux, "assign"), active, previous)
    active = cr.exclusive_by_target(recipe, active, previous)
    grey = cr.greyed(recipe, active)
    # A look that is off (or greyed) brings no assign variantSet: its rows are greyed too.
    for row in rows:
        row["greyed"] = row["assign_of"] in grey or not (active or {}).get(row["assign_of"], True)
    active = {**active, **{k: v for k, v in toggles.items() if "@" + ASSIGN_SET + ":" in k}}
    return {
        "name": name, "version": entry.parent.name,
        "files": [{**f, "variant_set": _set_of(f, sets), "greyed": f["id"] in grey}
                  for f in recipe["files"]] + rows,
        "active": active,
        "warnings": cr.warnings(recipe, active),
        "layers": department_layers(entry),
    }

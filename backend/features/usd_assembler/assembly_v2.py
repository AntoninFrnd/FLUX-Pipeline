# assembly_v2.py — versioned USD assemblies edited from the Library (USD_ASSEMBLER_V2
# step A3, decisions section 10). FLUX decides WHAT (instances, component versions);
# the DCC decides WHERE (layout product, read only here). A decor is an asset of type
# set (ADR 0097 point 3); its assembly product, base {project}_set_{name}_assembly:
#   assets/set/{name}/usd/assembly/vNNN/<base>_vNNN.usda    entry: kind=assembly, assetInfo,
#                                                            payload -> ./<base>_payload.usda,
#                                                            customLayerData.flux.instances_json
#   assets/set/{name}/usd/assembly/vNNN/<base>_payload.usda  sublayers: layout vNNN (if any) > contents
#   assets/set/{name}/usd/assembly/vNNN/<base>_contents.usda /{name}/{type}/{instance} kind=component,
#                                                            instanceable, reference -> component
#   assets/set/{name}/usd/assembly/last/<base>_last.usda     pointer layer (ADR 0017)
# The placement comes from the layout product of the same set (layout_publish.py); each
# assembly version pins the layout vNNN its last/ points at. Every edit writes a new
# version so a shot can freeze one. Paths are relative (ADR 0025).

from __future__ import annotations

import json
import re
from pathlib import Path

from core.logger import get_logger
from flux_naming import layout
from flux_naming.constants import LAST_LABEL, PRODUCT_ASSEMBLY, PRODUCT_LAYOUT
from flux_naming.naming import build_product_filename, get_base_name, is_version_label, project_token, validate_token

from .component_auto import COMPONENT_EXT, SET_TYPE, _rel, component_dir, component_base
from .structure.naming import sanitize_token

log = get_logger("usd_assembler.assembly_v2")

ASSEMBLY_EXT = ".usda"
_PRIM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# ── locations ────────────────────────────────────────────────────────────────

def _entity(project_path: str | Path, name: str) -> dict:
    return {"project": project_token(project_path), "type": SET_TYPE, "name": name}


def _product(project_path: str | Path, name: str, product: str) -> tuple[Path, str]:
    """(product dir, last_pointer base) of a product of set *name*."""
    entity = _entity(project_path, name)
    return (layout.product_dir(Path(project_path), entity, product),
            get_base_name(build_product_filename(entity, product)))


def assembly_dir(project_path: str | Path, name: str) -> Path:
    """``assets/set/{name}/usd/assembly``: the folder of its vNNN/ and last/."""
    return _product(project_path, name, PRODUCT_ASSEMBLY)[0]


def assembly_base(project_path: str | Path, name: str) -> str:
    return _product(project_path, name, PRODUCT_ASSEMBLY)[1]


def layout_dir(project_path: str | Path, name: str) -> Path:
    return _product(project_path, name, PRODUCT_LAYOUT)[0]


def layout_base(project_path: str | Path, name: str) -> str:
    return _product(project_path, name, PRODUCT_LAYOUT)[1]


def ensure_asset(project_path: str | Path, name: str) -> Path:
    """Register the decor as an asset of type set (type token, name token, folder) if
    needed. A name already used by an asset of another type is refused."""
    from core.tokens_store import add_token, load_tokens
    from flux_naming.tokens import type_of_name

    from features.folder_manager.api import create_asset

    project = Path(project_path)
    tokens = load_tokens(project) or {}
    known = type_of_name(tokens, name)
    if known is not None and known != SET_TYPE:
        raise ValueError(f"{name} est deja un asset de type {known} : choisis un autre nom pour le decor")
    if known is None:
        if SET_TYPE not in tokens.get("type", []):
            add_token(project, "type", SET_TYPE)
        create_asset(project, SET_TYPE, name)
    return assembly_dir(project, name)


def _check_name(name: str) -> str:
    err = validate_token(name or "")
    if err:
        raise ValueError(f"nom de decor invalide : {name!r} ({err})")
    return name


def version_entry(parent: Path, base: str, version: str) -> Path:
    return parent / version / f"{base}_{version}{ASSEMBLY_EXT}"


def assembly_versions(parent: Path, base: str) -> list[str]:
    """vNNN labels whose entry file exists, ascending."""
    from core.publish_store.publish_layout import version_dirs

    return [d.name for _, d in version_dirs(parent) if version_entry(parent, base, d.name).is_file()]


def current_entry(project_path: str | Path, name: str) -> Path | None:
    """Entry layer of the version last/ points at (else the highest vNNN)."""
    from core.publish_store import last_pointer as lp

    parent, base = _product(project_path, name, PRODUCT_ASSEMBLY)
    versions = assembly_versions(parent, base)
    label = (lp.read_last(parent, base, ASSEMBLY_EXT) or {}).get("version")
    version = label if label in versions else (versions[-1] if versions else None)
    return version_entry(parent, base, version) if version else None


def pinned_layout(project_path: str | Path, name: str) -> Path | None:
    """Layout file a new assembly version sublayers: the vNNN the layout last/ points at
    (frozen, ADR 0017)."""
    from core.publish_store import last_pointer as lp

    folder, base = _product(project_path, name, PRODUCT_LAYOUT)
    version = (lp.read_last(folder, base, ASSEMBLY_EXT) or {}).get("version")
    if not version:
        return None
    path = folder / version / f"{base}_{version}{ASSEMBLY_EXT}"
    return path if path.is_file() else None


# ── reading instances ────────────────────────────────────────────────────────

def _require_component(project_path: Path, component: str, version: str) -> Path:
    target = _component_target(project_path, component, version)
    if not target.is_file():
        raise ValueError(f"component {component} {version or LAST_LABEL} introuvable (generer le component d'abord)")
    return target


def _component_target(project_path: Path, component: str, version: str) -> Path:
    """last/ pointer or vNNN entry of the component of asset *component*."""
    from core.publish_store import last_pointer as lp

    parent, base = component_dir(project_path, component), component_base(project_path, component)
    if parent is None:
        raise ValueError(f"asset inconnu : {component!r}")
    if version in ("", LAST_LABEL):
        return lp.last_path(parent, base, COMPONENT_EXT)
    if not is_version_label(version):
        raise ValueError(f"version invalide : {version!r}")
    return parent / version / f"{base}_{version}{COMPONENT_EXT}"


def read_instances(project_path: str | Path, name: str) -> list[dict]:
    """Current instances ``[{"name", "type", "component", "version"[, "choices"]}]``,
    from ``customLayerData.flux.instances_json`` of the current entry."""
    from pxr import Sdf

    entry = current_entry(project_path, name)
    if entry is None:
        raise ValueError(f"decor introuvable : {name}")
    layer = Sdf.Layer.OpenAsAnonymous(str(entry))
    flux = dict(layer.customLayerData).get("flux", {}) if layer else {}
    raw = flux.get("instances_json") if isinstance(flux, dict) else None
    return [dict(i) for i in json.loads(raw)] if raw else []


# ── editing ──────────────────────────────────────────────────────────────────

def _type_of(project_path: Path, component: str) -> str:
    from core.tokens_store import load_tokens
    from flux_naming.tokens import type_of_name

    type_ = type_of_name(load_tokens(project_path) or {}, component)
    if type_ is None:
        raise ValueError(f"asset inconnu : {component!r}")
    return type_


def _next_name(instances: list[dict], base: str) -> str:
    taken = {i["name"] for i in instances}
    n = 1
    while f"{base}_{n:02d}" in taken:
        n += 1
    return f"{base}_{n:02d}"


def _find(instances: list[dict], name: str) -> dict:
    for inst in instances:
        if inst["name"] == name:
            return inst
    raise ValueError(f"instance introuvable : {name}")


def apply_ops(project_path: str | Path, instances: list[dict], ops: list[dict]) -> tuple[list[dict], list[str]]:
    """Apply edit *ops* to a copy of *instances*. Returns (instances, warnings).

    ops: {"op": "add", "component", "count"=1, "version"="last"} |
         {"op": "remove", "name"} | {"op": "duplicate", "name"} |
         {"op": "rename", "name", "new_name"} |
         {"op": "relink", "name", "component", "version"="last"} |
         {"op": "set_version", "name" | "all": true, "version"} |
         {"op": "set_choice", "name", "set", "choice"} (variantSet of the component,
         "" = component default)
    """
    project = Path(project_path)
    out = [dict(i) for i in instances]
    warnings: list[str] = []
    for op in ops:
        kind = op.get("op")
        if kind == "add":
            comp = str(op.get("component") or "")
            version = str(op.get("version") or LAST_LABEL)
            _require_component(project, comp, version)
            type_ = _type_of(project, comp)
            for _ in range(max(1, min(int(op.get("count") or 1), 500))):
                out.append({"name": _next_name(out, sanitize_token(comp)), "type": type_,
                            "component": comp, "version": version})
        elif kind == "remove":
            out.remove(_find(out, str(op.get("name"))))
        elif kind == "duplicate":
            src = _find(out, str(op.get("name")))
            out.append({**src, "name": _next_name(out, sanitize_token(src["component"]))})
        elif kind == "rename":
            inst = _find(out, str(op.get("name")))
            new = str(op.get("new_name") or "")
            if not _PRIM_RE.match(new):
                raise ValueError(f"nom d'instance invalide : {new!r}")
            if any(i["name"] == new for i in out if i is not inst):
                raise ValueError(f"instance deja existante : {new}")
            warnings.append(f"{inst['name']} renomme en {new} : un placement publie vise l'ancien chemin")
            inst["name"] = new
        elif kind == "relink":
            inst = _find(out, str(op.get("name")))
            comp = str(op.get("component") or "")
            version = str(op.get("version") or LAST_LABEL)
            _require_component(project, comp, version)
            inst.update(component=comp, version=version, type=_type_of(project, comp))
            dropped = set(inst.get("choices") or {})
            inst["choices"] = _keep_known_choices(project, inst)
            warnings.extend(f"{inst['name']} : choix {s} perdu (le nouveau component ne l'a pas)"
                            for s in sorted(dropped - set(inst["choices"])))
        elif kind == "set_choice":
            inst = _find(out, str(op.get("name")))
            vset = str(op.get("set") or "")
            choice = str(op.get("choice") or "")
            if not _PRIM_RE.match(vset):
                raise ValueError(f"variantSet invalide : {vset!r}")
            available = _component_choices(project, inst["component"], inst["version"])
            if choice and choice not in available.get(vset, []):
                raise ValueError(
                    f"{inst['component']} : choix {choice!r} inconnu pour {vset} "
                    f"({', '.join(available.get(vset, [])) or 'aucun'})")
            choices = dict(inst.get("choices") or {})
            if choice:
                choices[vset] = choice
            else:
                choices.pop(vset, None)
            inst["choices"] = choices
        elif kind == "set_version":
            version = str(op.get("version") or LAST_LABEL)
            targets = out if op.get("all") else [_find(out, str(op.get("name")))]
            for inst in targets:
                _require_component(project, inst["component"], version)
                inst["version"] = version
                inst["choices"] = _keep_known_choices(project, inst)
        else:
            raise ValueError(f"operation inconnue : {kind!r}")
    for inst in out:
        if not inst.get("choices"):        # no selection = the component's own default
            inst.pop("choices", None)
    return out, warnings


def _component_choices(project_path: Path, component: str, version: str) -> dict[str, list[str]]:
    """{variantSet: [choice...]} offered by a component entry (ADR 0023 / 0024)."""
    from core.publish_store.last_pointer import read_layer_flux

    from .component_auto import entry_variant_sets

    entry = _component_target(project_path, component, version)
    if entry.is_file() and entry.parent.name == LAST_LABEL:
        # last/ is a pointer layer (ADR 0017): the recipe lives in the version it targets.
        target = (read_layer_flux(entry) or {}).get("target")
        if target and (entry.parent / target).is_file():
            entry = entry.parent / target
    return entry_variant_sets(entry) if entry.is_file() else {}


def _keep_known_choices(project_path: Path, inst: dict) -> dict[str, str]:
    """Drop the choices the instance's component no longer offers."""
    available = _component_choices(project_path, inst["component"], inst["version"])
    return {s: c for s, c in (inst.get("choices") or {}).items() if c in available.get(s, [])}


def _layout_warnings(layout_path: Path | None, root: str, instances: list[dict]) -> list[str]:
    """Layout overs on prims that no longer exist (renamed / removed instance)."""
    from pxr import Sdf

    if layout_path is None:
        return []
    layer = Sdf.Layer.FindOrOpen(str(layout_path))
    if layer is None:
        return []
    live = {f"/{root}/{sanitize_token(i['type'])}/{i['name']}" for i in instances}
    out: list[str] = []
    top = layer.GetPrimAtPath(Sdf.Path(f"/{root}"))
    for group in (top.nameChildren if top is not None else []):
        out += [f"placement orphelin dans le layout : {p.path.pathString}"
                for p in group.nameChildren if p.path.pathString not in live]
    return out


# ── authoring ────────────────────────────────────────────────────────────────

def _author(folder: Path, base: str, project: Path, name: str, version: str,
            instances: list[dict], layout_path: Path | None) -> Path:
    from pxr import Sdf

    from .extents import author_extents_hint, compute_extents_hint

    folder.mkdir(parents=True, exist_ok=True)
    root_name = sanitize_token(name)

    contents_path = folder / f"{base}_contents{ASSEMBLY_EXT}"
    contents = Sdf.Layer.CreateNew(str(contents_path))
    root = Sdf.PrimSpec(contents, root_name, Sdf.SpecifierDef, "Xform")
    root.kind = "assembly"
    groups: dict[str, Sdf.PrimSpec] = {}
    for inst in instances:
        group_name = sanitize_token(inst["type"])
        group = groups.get(group_name)
        if group is None:
            group = groups[group_name] = Sdf.PrimSpec(root, group_name, Sdf.SpecifierDef, "Xform")
            group.kind = "group"
        target = _component_target(project, inst["component"], inst["version"])
        # Typeless: the component's own root type (SkelRoot for a character) must come
        # through the reference, a typed "Xform" here would override it and break skinning.
        prim = Sdf.PrimSpec(group, inst["name"], Sdf.SpecifierDef)
        prim.kind = "component"
        prim.instanceable = True
        prim.referenceList.prependedItems = [Sdf.Reference(_rel(target, folder))]
        # An instance may pick a choice of a component variantSet; none = the default.
        for vset, choice in sorted((inst.get("choices") or {}).items()):
            prim.variantSelections[vset] = choice
    contents.defaultPrim = root_name
    contents.Save()

    payload_path = folder / f"{base}_payload{ASSEMBLY_EXT}"
    payload = Sdf.Layer.CreateNew(str(payload_path))
    payload.subLayerPaths[:] = ([_rel(layout_path, folder)] if layout_path is not None else []) \
        + [f"./{contents_path.name}"]
    payload.defaultPrim = root_name
    payload.Save()

    entry_path = folder / f"{base}_{version}{ASSEMBLY_EXT}"
    entry = Sdf.Layer.CreateNew(str(entry_path))
    top = Sdf.PrimSpec(entry, root_name, Sdf.SpecifierDef, "Xform")
    top.kind = "assembly"
    top.assetInfo = {"name": name, "version": version,
                     "identifier": Sdf.AssetPath(f"./{entry_path.name}")}
    top.payloadList.prependedItems = [Sdf.Payload(f"./{payload_path.name}")]
    # Bound drawable while the payload is unloaded (USD strategy R2); built from the
    # components' own hints, their geometry is not read.
    author_extents_hint(top, compute_extents_hint(payload_path))
    entry.defaultPrim = root_name
    entry.customLayerData = {"flux": {
        "assembly": name, "version": version,
        # A JSON string: USD dictionaries cannot hold a list of dictionaries.
        "instances_json": json.dumps([{**{k: str(inst[k]) for k in ("name", "type", "component", "version")},
                                       **({"choices": {str(s): str(c) for s, c in inst["choices"].items()}}
                                          if inst.get("choices") else {})}
                                      for inst in instances]),
    }}
    entry.Save()
    return entry_path


def write_version(project_path: str | Path, name: str, instances: list[dict], *,
                  user: str = "", force: bool = False, layout_path: Path | None = None) -> dict | None:
    """Author a new assembly version for *instances*; None if nothing changed.

    *layout_path*: layout file to sublayer (default: the pinned layout, see pinned_layout).
    """
    from flux_naming.naming import format_version
    from core.publish_store import last_pointer as lp
    from core.publish_store.publish_layout import (
        discard_rendered_version, reserve_version, sequence_folder,
    )

    project = Path(project_path)
    _check_name(name)
    if not force and current_entry(project, name) is not None and read_instances(project, name) == instances:
        return None
    parent = ensure_asset(project, name)
    base = assembly_base(project, name)
    pinned = layout_path if layout_path is not None else pinned_layout(project, name)
    ver = reserve_version(parent, base, ASSEMBLY_EXT)
    folder = sequence_folder(parent, base, ver)
    version = format_version(ver)
    try:
        entry = _author(folder, base, project, name, version, instances, pinned)
    except Exception:
        discard_rendered_version(parent, base, ASSEMBLY_EXT, ver, is_sequence=True)
        raise
    last = lp.write_last(parent, base, ASSEMBLY_EXT, entry, ver, lp.MODE_LAYER, user=user)
    log.info("Assembly %s %s -> %s (%d instances)", name, version, folder, len(instances))
    return {"version": version, "folder": folder, "entry": entry, "last": last,
            "warnings": _layout_warnings(pinned, sanitize_token(name), instances)}


def create_assembly(project_path: str | Path, name: str, *, source: str | None = None,
                    user: str = "") -> dict:
    """New decor, empty or duplicated from *source* (its current instances)."""
    project = Path(project_path)
    _check_name(name)
    if current_entry(project, name) is not None:
        raise ValueError(f"le decor {name} existe deja")
    instances = read_instances(project, source) if source else []
    return write_version(project, name, instances, user=user, force=True)


def edit_assembly(project_path: str | Path, name: str, ops: list[dict], *, user: str = "") -> dict:
    """Apply *ops* and write a new version."""
    project = Path(project_path)
    instances, warnings = apply_ops(project, read_instances(project, name), ops)
    res = write_version(project, name, instances, user=user)
    if res is None:
        return {"version": None, "warnings": warnings, "unchanged": True}
    res["warnings"] = warnings + res["warnings"]
    return res

# publish.py — place a light layered asset into the Flux publish layout (ADR 0017, 0097).
#
# The whole light asset (root + model/skel/anim) lives in ONE immutable version folder of
# its {variant} folder, and last/ holds a pointer layer to it:
#   <variant>/vNNN/<base>.usd + <base>_{model,skel,anim}.usd    (never rewritten)
#   <variant>/last/<base>_last.usd                              ~1 KB layer, subLayers = [@../vNNN/<base>.usd@]
# The root keeps pointing at its sibling sublayers by relative name, so a version folder
# composes on its own.

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from core.logger import get_logger
from flux_naming.constants import DEFAULT_VARIANT
from flux_naming.naming import format_version
from core.publish_store import last_pointer as lp
from core.publish_store.modif_log import append_log
from core.paths import ensure_dir
from core.publish_store.publish_layout import (
    discard_rendered_version, reserve_layered_version, sequence_folder,
)

from .contract import LightAsset
from .skel_export import author_light_asset, author_motion_only

log = get_logger("usd_export.publish")


def _match_rig(project_path, name: str | None, joints: list[str],
               variant: str = "") -> tuple[list[str], list[str]]:
    """(joints, warnings): the animated joints checked against the rig of asset *name*
    (motion only: the skeleton comes from the asset). A rig imported in Maya from the
    asset USD gets an extra root joint named after the Skeleton prim ("Skeleton/joint1"):
    that prefix is dropped when it makes every joint match. Never raises."""
    rig, warnings = _rig_joints(project_path, name, variant)
    if rig is None:
        return joints, warnings
    if any(j not in rig for j in joints):
        stripped = [j.split("/", 1)[1] if "/" in j else j for j in joints]
        heads = {j.split("/", 1)[0] for j in joints}
        if len(heads) == 1 and all(j in rig for j in stripped):
            return stripped, [f"racine {heads.pop()} retiree : les joints suivent le rig de {name}"]
    missing = [j for j in joints if j not in rig]
    if not missing:
        return joints, []
    shown = ", ".join(missing[:5]) + (" ..." if len(missing) > 5 else "")
    return joints, [f"{len(missing)} joint(s) anime(s) absent(s) du rig de {name} : {shown}"]


def _rig_publishes(project_path, name: str, variant: str = "") -> list[Path]:
    """Version roots of the rig publishes of asset *name* (last/ followed), the ones of
    *variant* first, then the default variant, then the others."""
    from features.usd_assembler.resolve.base import ResolveError
    from features.usd_assembler.resolve.flux_resolver import FluxResolver

    resolver = FluxResolver(project_path)
    pubs = resolver.list_publish_bases(name, "rig")
    order = {v: i for i, v in enumerate(dict.fromkeys([variant, DEFAULT_VARIANT]))}
    out: list[Path] = []
    for pub in sorted(pubs, key=lambda p: order.get(p["variant"], len(order))):
        try:
            out.append(Path(resolver.resolve_root(name, "rig", task=pub["task"], variant=pub["variant"],
                                                  base_name=pub["base"]).path))
        except ResolveError:
            continue
    return out


def _rig_candidates(project_path, name: str, variant: str = "") -> list[Path]:
    """Layers that may hold the skeleton of asset *name*, best first: its component
    (when created, ADR 0023), then its rig publishes (see _rig_publishes)."""
    from features.usd_assembler.component_auto import component_last

    comp = component_last(project_path, name)
    return ([comp] if comp is not None else []) + _rig_publishes(project_path, name, variant)


def _rig_joints(project_path, name: str | None,
                variant: str = "") -> tuple[set[str] | None, list[str]]:
    """Joints of the skeleton published for asset *name*, or (None, [warning])."""
    if not name:
        return None, ["anim sans perso reconnu : impossible de verifier le squelette"]
    try:
        from pxr import Usd, UsdSkel

        entries = [p for p in _rig_candidates(project_path, name, variant) if p.is_file()]
        if not entries:
            return None, [f"asset {name} : ni component ni rig USD publie, squelette non verifie"]
        for entry in entries:
            stage = Usd.Stage.Open(str(entry))
            skel = next((UsdSkel.Skeleton(p) for p in stage.Traverse() if p.IsA(UsdSkel.Skeleton)), None)
            if skel is not None:
                return set(skel.GetJointsAttr().Get() or []), []
        return None, [f"l'asset {name} n'a pas de squelette publie (publie son rig)"]
    except Exception as exc:        # noqa: BLE001 - a check never blocks a publish
        return None, [f"squelette de {name} non verifie : {exc}"]


def _rig_needs_republish(project_path, name: str, variant: str) -> list[str]:
    """A new geo (new points, new proxy) while a rig is published: the rig's weights
    target the previous geometry and proxy (ADR 0034), say it must be republished."""
    try:
        from features.usd_assembler.resolve.flux_resolver import FluxResolver

        pubs = FluxResolver(project_path).list_publish_bases(name, "rig")
    except Exception:           # noqa: BLE001 - a hint never blocks a publish
        return []
    hit = next((p for p in pubs if p["variant"] in (variant, DEFAULT_VARIANT)), None)
    if hit is None:
        return []
    return [f"{hit['base']} est deja publie : republie le rig pour que ses poids "
            "suivent cette geo et son nouveau proxy"]


def log_usd_publish(
    user: str, project_path: str | Path, dest_folder: Path, base: str, version: str, ext: str, description: str
) -> None:
    """Record a USD publish like any other publish: its note beside the versions, then the team
    activity feed. Never fatal: the files are already published."""
    author = user or "unknown"
    try:
        from features.activity.api import log_publish

        append_log(dest_folder, base, version, description, author)
        log_publish(author, f"{base}_{version}{ext}", Path(project_path).name, dest_folder=dest_folder)
    except Exception as exc:  # noqa: BLE001 - the publish itself succeeded
        log.warning("Publish log of %s %s failed (non-fatal): %s", base, version, exc)


def publish_light_asset(
    asset: LightAsset,
    project_path: str | Path,
    *,
    dest_dir: str | Path,
    base_name: str,
    fmt: str = "usd",
    user: str = "",
    description: str = "",
) -> dict:
    """Author *asset* into a new immutable version folder and point last/ at it.

    *dest_dir* is the {variant} publish folder (layout.variant_dir, resolve_publish_path);
    *base_name* the publish base ``{project}_{type}_{name}_{step}_{task}_{variant}`` (or
    its shot form). The publish keeps only its department's data
    (departments.restrict_light_asset) and its prim root is the asset name, the
    character of a shot anim, or /cameras, /lights for a shot layout / light.

    Returns {"root": Path (last/ pointer, or the version root if last/ is locked),
    "version": "vNNN", "folder": version folder, "version_root": Path, "layers": {...},
    "component": component version refreshed or None, "warnings": [...]}.
    """
    from .departments import (
        SHOT_PRIM_ROOTS, character_name, contribution, is_motion_only, restrict_light_asset,
    )

    base = base_name
    contrib = contribution(base)
    if contrib is None:
        raise ValueError(f"nom de publish invalide : {base} (convention ADR 0097)")
    asset, warnings = restrict_light_asset(asset, contrib)
    motion_only = is_motion_only(contrib)
    root_name = contrib["name"] or None
    if contrib["kind"] == "shot" and contrib["step"] in SHOT_PRIM_ROOTS:
        root_name = SHOT_PRIM_ROOTS[contrib["step"]]    # /cameras, /lights
    if motion_only and contrib["kind"] == "shot":
        root_name = character_name(contrib, project_path) or None
        if root_name is None:
            raise ValueError(f"anim de plan sans perso : la task ({contrib['task']}) doit etre "
                             "le name de l'asset anime (ex. ..._anim_dingo_main)")
    if motion_only:
        if asset.anim is None or not asset.anim.joints:
            raise ValueError("aucune anim a publier : rien ne bouge sur la plage demandee "
                             "(active la plage d'animation et selectionne le rig)")
        joints, rig_warnings = _match_rig(project_path, root_name, asset.anim.joints, contrib["variant"])
        warnings += rig_warnings
        if joints != asset.anim.joints:
            asset = replace(asset, anim=replace(asset.anim, joints=joints))
    parent = Path(dest_dir)
    ensure_dir(parent)
    ext = f".{fmt.lstrip('.')}"

    ver = reserve_layered_version(parent, base)
    folder = sequence_folder(parent, base, ver)
    version_str = format_version(ver)

    # rig (ADR 0034): the skin lands on the meshes (and proxies) of the published model.
    skin_kw: dict = {}
    skin_meshes = [m for m in asset.meshes if m.skin_only]
    if skin_meshes and not motion_only:
        from .rig_skin import skin_targets

        targets, proxy_skins, skin_warnings = skin_targets(project_path, root_name, skin_meshes,
                                                           variant=contrib["variant"])
        warnings += skin_warnings
        skin_kw = {"skin_targets": targets, "proxy_skins": proxy_skins}

    # Author straight into the reserved version folder (no rename, ADR 0017 U3b rule).
    light = replace(asset, asset=base)
    try:
        if motion_only:
            authored = author_motion_only(light, folder, fmt=fmt.lstrip("."), root_name=root_name)
        else:
            authored = author_light_asset(light, folder, fmt=fmt.lstrip("."), version_label=None,
                                          root_name=root_name, **skin_kw)
    except Exception:
        discard_rendered_version(parent, base, ext, ver, is_sequence=True)
        raise

    root = authored["root"]
    last = lp.write_last(parent, base, ext, folder, ver, lp.MODE_LAYER, user=user,
                         layer_target=f"{folder.name}/{root.name}")

    log.info("Published light asset %s (%s) -> %s", base, version_str, folder)
    log_usd_publish(user, project_path, parent, base, version_str, ext, description)

    # USD_ASSEMBLER_V2 A1 / ADR 0019: proxy layer beside the version root, then the
    # asset (component). Never fails.
    from features.usd.publish_hooks import after_usd_publish

    component = after_usd_publish(parent, base, ext, root, user=user)["component"]

    if contrib["kind"] == "asset" and contrib["step"] == "geo":
        warnings += _rig_needs_republish(project_path, contrib["name"], contrib["variant"])
    for w in warnings:
        log.warning("Light asset %s: %s", base, w)
    return {"root": last or root, "version": version_str, "folder": folder,
            "version_root": root, "layers": authored,
            "component": component["version"] if component else None, "warnings": warnings}

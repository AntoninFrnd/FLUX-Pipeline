# departments.py — which department a USD publish contributes to (ADR 0019, 0034, 0097).
#
# One USD publish = one department. The step of an asset publish names it.
# Pure python, no pxr.

from __future__ import annotations

from dataclasses import replace

from .contract import LightAsset

# Asset step -> department layer of the asset (component). Strength: higher = stronger
# (AYON defaults). look = the shading step.
ASSET_DEPARTMENTS: dict[str, str] = {"geo": "model", "groom": "groom", "shading": "look", "rig": "rig"}
DEPARTMENT_ORDER: dict[str, int] = {"model": 100, "groom": 175, "look": 200, "rig": 300}
# Asset step published as a standalone skeleton animation (a clip), not in the asset.
CLIP_STEPS = frozenset({"anim"})
# What FLUX extracts from the scene when it writes the USD of that step itself, and
# how to say it in the Publisher. ONE table for backend and UI (GET /usd/departments).
# "writer" says which exporter runs: "native" (the software's own export, checked by FLUX)
# or "light" (skeleton motion, cameras, lights extracted by FLUX).
ASSET_EXPORT_CONTENT: dict[str, dict] = {
    "geo":  {"what": "geometrie seule (points, faces, normales, UV)", "writer": "native",
             "include": {"geo": True, "skel": False, "anim": False, "weights": False, "uv": True}},
    "rig":  {"what": "squelette en rest pose + poids de skin (boneCapture)", "writer": "native",
             "include": {"geo": True, "skel": True, "anim": False, "weights": True, "uv": False}},
    "anim": {"what": "rotations des joints animes", "writer": "light",
             "include": {"geo": False, "skel": True, "anim": True, "weights": False, "uv": False}},
    "groom": {"what": "courbes des poils et des cheveux, au repos", "writer": "native",
              "include": {"geo": True, "skel": False, "anim": False, "weights": False, "uv": False}},
    "shading": {"what": "materiaux et assignations (sans geometrie)", "writer": "native",
                "include": {"geo": False, "skel": False, "anim": False, "weights": False, "uv": False}},
}

# Name of each preset in the Publisher (the anim clip is shown "anim", 2026-09-26).
PRESET_LABELS: dict[str, str] = {"geo": "model", "rig": "rig", "groom": "groom", "anim": "anim", "shading": "look"}


# Shot steps FLUX writes itself: the motion of ONE character (2026-09-18), its simulation, the
# shot cameras in layout and the shot lights in light (2026-09-27, Maya presets
# "camera" / "light"). Prim root of a camera / light publish: /cameras, /lights.
SHOT_EXPORT_CONTENT: dict[str, dict] = {
    "anim": {"department": "animation", "label": "anim", "writer": "native",
             "what": "animation des personnages et accessoires du plan, un fichier par élément",
             "include": {"geo": False, "skel": True, "anim": True, "weights": False, "uv": False}},
    "cfx": {"department": "simulation", "label": "cfx", "writer": "native",
            "what": "points simulés des personnages du plan (muscles, peau, tissus), un fichier par élément",
            "include": {"geo": True, "skel": False, "anim": True, "weights": False, "uv": False}},
    "layout": {"department": "layout", "label": "camera", "writer": "light",
               "what": "cameras du plan (animees), sans geometrie ni lumiere",
               "include": {"geo": False, "skel": False, "anim": False, "weights": False, "uv": False}},
    "light": {"department": "lighting", "label": "light", "writer": "light",
              "what": "lumieres du plan (animees), sans geometrie ni camera",
              "include": {"geo": False, "skel": False, "anim": False, "weights": False, "uv": False}},
}
# Shot step -> what it keeps and its prim root, for the camera / light presets.
SHOT_CAMERA_STEPS = frozenset({"layout"})
SHOT_LIGHT_STEPS = frozenset({"light"})
SHOT_PRIM_ROOTS: dict[str, str] = {"layout": "cameras", "light": "lights"}


def publisher_table() -> dict[str, dict]:
    """{step: {"department", "label", "what", "writer", "include"}} for the asset steps
    FLUX exports in USD. "label" is the preset name shown in the Publisher."""
    out: dict[str, dict] = {}
    for step, content in sorted(ASSET_EXPORT_CONTENT.items()):
        out[step] = {"department": ASSET_DEPARTMENTS.get(step, "clip"),
                     "label": PRESET_LABELS.get(step, step), **content}
    return out


def contribution(base: str) -> dict | None:
    """{"kind": "asset" | "clip" | "shot", "department", "name", "step", "task", "variant"}
    for a publish base name, None when it does not parse as a FLUX name.

    "name" is the asset of an asset publish, None for a shot publish."""
    from flux_naming.naming import parse_filename

    parsed = parse_filename(f"{base}.usd")
    if not parsed:
        return None
    step, task, variant = parsed["step"], parsed["task"], parsed["variant"]
    if parsed["is_shot"]:
        return {"kind": "shot", "department": None, "name": None,
                "step": step, "task": task, "variant": variant}
    return {"kind": "clip" if step in CLIP_STEPS else "asset",
            "department": ASSET_DEPARTMENTS.get(step), "name": parsed["name"],
            "step": step, "task": task, "variant": variant}


def is_motion_only(contrib: dict | None) -> bool:
    """A publish that carries nothing but skeleton motion: the animation clip of an asset."""
    return bool(contrib) and contrib["kind"] == "clip"


def _restrict_shot_camera_light(asset: LightAsset, step: str) -> tuple[LightAsset, list[str]]:
    """Shot layout keeps the cameras only, shot light the lights only."""
    from .contract import SkeletonData

    cameras = step in SHOT_CAMERA_STEPS
    kept = asset.cameras if cameras else asset.lights
    if not kept:
        raise ValueError(
            f"aucune {'camera' if cameras else 'lumiere'} a publier : "
            f"{'ajoute une camera' if cameras else 'ajoute une lumiere'} a la scene (ou a la selection)")
    warnings: list[str] = []
    if asset.meshes or asset.skeleton.joints or asset.anim is not None:
        warnings.append("geometrie / squelette ignores : ce publish ne contient que "
                        + ("les cameras" if cameras else "les lumieres"))
    other = asset.lights if cameras else asset.cameras
    if other:
        warnings.append("lumieres ignorees : elles se publient en light" if cameras
                        else "cameras ignorees : elles se publient en layout")
    return replace(asset, meshes=[], anim=None, skeleton=SkeletonData([], [], []),
                   cameras=list(asset.cameras) if cameras else [],
                   lights=[] if cameras else list(asset.lights)), warnings


def restrict_light_asset(asset: LightAsset, contrib: dict) -> tuple[LightAsset, list[str]]:
    """Keep only what the publish department owns; ValueError for a step the light export
    does not write. Returns (asset, warnings)."""
    step = contrib["step"]
    if contrib["kind"] == "shot" and step in SHOT_CAMERA_STEPS | SHOT_LIGHT_STEPS:
        return _restrict_shot_camera_light(asset, step)
    if not is_motion_only(contrib):
        raise ValueError(
            f"step {step} non publiable en USD leger : seulement l'anim d'un asset, les cameras (layout) "
            "et les lumieres (light) d'un plan")
    warnings: list[str] = []
    if asset.meshes:
        warnings.append("geometrie ignoree : une anim ne contient que le mouvement")
    if asset.cameras or asset.lights:
        warnings.append("cameras et lumieres ignorees : elles se publient a part dans le plan")
    return replace(asset, meshes=[], cameras=[], lights=[]), warnings

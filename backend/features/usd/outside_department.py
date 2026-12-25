"""What a USD publish adds or changes outside its department: a light in the effects, a character moved by the lighting.

Nothing is refused, the order of the departments decides who wins. The version only says it, so whoever looks for where
an edit comes from finds it.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from core.project_setup import is_project_root
from flux_naming import layout
from flux_naming.naming import FileTokens, parse_filename
from flux_usd.core.departments import GEOMETRY, MATERIALS, VOLUMES
from pxr import Sdf, Usd

from features.usd._shot_lines import find_shot_file
from features.usd.component_file import asset_tokens

ANIMATION = "animation"
CAMERA = "camera"
GEOMETRY_EDIT = "geometry"
LIGHT = "light"
MATERIAL = "material"
PLACEMENT = "placement"
VOLUME = "volume"

# What each step publishes. A step that is not here, one of the project's own, is never flagged.
_SHOT_STEPS = {
    "layout": {CAMERA, GEOMETRY_EDIT, PLACEMENT},
    "anim": {ANIMATION, CAMERA, GEOMETRY_EDIT, PLACEMENT},
    "cfx": {ANIMATION, GEOMETRY_EDIT, PLACEMENT},
    "crowd": {ANIMATION, GEOMETRY_EDIT, PLACEMENT},
    "fx": {GEOMETRY_EDIT, MATERIAL, PLACEMENT, VOLUME},
    "light": {LIGHT},
    "render": set[str](),
    "comp": set[str](),
}
_ASSET_STEPS = {
    "geo": {GEOMETRY_EDIT, PLACEMENT},
    "rig": {ANIMATION, GEOMETRY_EDIT, PLACEMENT},
    "groom": {GEOMETRY_EDIT, PLACEMENT},
    "shading": {MATERIAL},
}

_ANIMATION_TYPES = frozenset({"SkelAnimation", "SkelRoot", "Skeleton"})


def find_outside_edits(folder: Path, base: str, version_file: Path) -> list[str]:
    """The kinds of things *version_file* touches that its step does not publish, empty for a step nobody described.

    Only what the file itself holds counts, never what it references.
    """
    slots = parse_filename(base)
    if slots is None:
        return []
    steps = _SHOT_STEPS if slots["is_shot"] else _ASSET_STEPS
    own = steps.get(slots["step"])
    layer = Sdf.Layer.FindOrOpen(str(version_file))
    if own is None or layer is None:
        return []

    prims = _edited_prims(layer)
    types = _types_of(prims, _assembled_file(folder, slots))
    found: set[str] = set()
    for prim in prims:
        found |= _kinds(prim, types.get(_plain_path(prim), ""))
    return sorted(found - own)


def _edited_prims(layer: Sdf.Layer) -> list[Sdf.PrimSpec]:
    """The prims that the file adds, or gives a property to."""
    prims: list[Sdf.PrimSpec] = []

    def collect(path: Sdf.Path) -> None:
        if not (path.IsPrimPath() or path.IsPrimVariantSelectionPath()):
            return
        prim = layer.GetPrimAtPath(path)
        if prim and (prim.specifier == Sdf.SpecifierDef or prim.properties):
            prims.append(prim)

    layer.Traverse(Sdf.Path.absoluteRootPath, collect)
    return prims


def _types_of(prims: Iterable[Sdf.PrimSpec], assembled: Path | None) -> dict[Sdf.Path, str]:
    """The type of each prim. An edit seldom repeats it: the assembled file, which holds the original, tells it."""
    types: dict[Sdf.Path, str] = {}
    for prim in prims:
        path = _plain_path(prim)
        types[path] = types.get(path) or prim.typeName
    unknown = [path for path, prim_type in types.items() if not prim_type]
    if not unknown or assembled is None:
        return types

    stage = Usd.Stage.OpenMasked(str(assembled), Usd.StagePopulationMask(unknown))
    for path in unknown:
        prim = stage.GetPrimAtPath(path)
        if prim:
            types[path] = str(prim.GetTypeName())
    return types


def _assembled_file(folder: Path, slots: FileTokens) -> Path | None:
    project = next(filter(is_project_root, folder.resolve().parents), None)
    if project is None:
        return None
    try:
        if slots["is_shot"]:
            file = find_shot_file(project, slots["seq"], slots["shot"])
        else:
            file = layout.usd_entry_file(project, asset_tokens(project, slots["name"]))
    except ValueError:  # an entity the project does not know: its publish stands, nothing assembles it
        return None
    return file if file.is_file() else None


def _plain_path(prim: Sdf.PrimSpec) -> Sdf.Path:
    return prim.path.StripAllVariantSelections()


def _kinds(prim: Sdf.PrimSpec, prim_type: str) -> set[str]:
    kind = _kind_of_type(prim_type)
    if kind and (prim.specifier == Sdf.SpecifierDef or kind in (CAMERA, LIGHT, MATERIAL)):
        return {kind}

    # An edit of the prim of somebody else: what it changes counts, not the prim.
    kinds: set[str] = set()
    for name in list(prim.properties.keys()):
        if name.startswith("xformOp"):
            kinds.add(PLACEMENT)
        elif name.startswith("material:binding"):
            kinds.add(MATERIAL)
        elif kind:
            kinds.add(kind)
    return kinds


def _kind_of_type(prim_type: str) -> str:
    """The kind of thing a prim type is, empty for a group or a type that belongs to nobody."""
    if "Light" in prim_type:
        return LIGHT
    if prim_type == "Camera":
        return CAMERA
    if prim_type in MATERIALS:
        return MATERIAL
    if prim_type in VOLUMES:
        return VOLUME
    if prim_type in GEOMETRY:
        return GEOMETRY_EDIT
    if prim_type in _ANIMATION_TYPES:
        return ANIMATION
    return ""

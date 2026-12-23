"""Write in a published file the signature that the departments made on it are compared with, and read it back."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

import hashlib

from pxr import Sdf, Usd, Vt

from flux_usd.core.signature import LAYER_DATA, SIGNATURE, Names, Signature

_TOPOLOGY = ("curveVertexCounts", "faceVertexCounts", "faceVertexIndices")
_PRIMVARS = "primvars:"


def sign_layer(layer: Sdf.Layer) -> None:
    """Write the signature of *layer* in its metadata."""
    topology: dict[str, tuple[str, ...]] = {}
    uv_sets: dict[str, tuple[str, ...]] = {}
    joints: dict[str, tuple[str, ...]] = {}

    def collect(path: Sdf.Path) -> None:
        if not path.IsPrimPath():
            return
        prim = layer.GetPrimAtPath(path)
        place = _place(path)
        if part_topology := _topology(prim):
            topology[place] = part_topology
        # A part without UV sets is written too: it may have had some before.
        part_uv_sets = _uv_sets(prim)
        if part_topology or part_uv_sets:
            uv_sets[place] = part_uv_sets
        if skeleton_joints := _joints(prim):
            joints[place] = skeleton_joints

    layer.Traverse(Sdf.Path.absoluteRootPath, collect)

    signature = {"topology": _to_usd(topology), "uv_sets": _to_usd(uv_sets), "joints": _to_usd(joints)}
    data = dict(layer.customLayerData)
    data[LAYER_DATA] = {**data.get(LAYER_DATA, {}), SIGNATURE: signature}
    layer.customLayerData = data


def read_signature(stage: Usd.Stage) -> Signature | None:
    """The signature of the file that *stage* opened, through its `live/` pointer if any. None: the file has none."""
    for layer in stage.GetLayerStack(includeSessionLayers=False):
        signature = layer.customLayerData.get(LAYER_DATA, {}).get(SIGNATURE)
        if signature is not None:
            return Signature(
                topology=_from_usd(signature["topology"]),
                uv_sets=_from_usd(signature["uv_sets"]),
                joints=_from_usd(signature["joints"]),
            )
    return None


def _place(path: Sdf.Path) -> str:
    variants = ""
    for prefix in path.GetPrefixes():
        if prefix.IsPrimVariantSelectionPath():
            set_name, variant = prefix.GetVariantSelection()
            variants += f"{{{set_name}={variant}}}"
    return f"{path.StripAllVariantSelections()}{variants}"


def _topology(prim: Sdf.PrimSpec) -> tuple[str, ...]:
    digest = hashlib.blake2b(digest_size=8)
    is_empty = True
    for name in _TOPOLOGY:
        values = _default(prim, name)
        if values is not None:
            digest.update(f"{name} {len(values)} ".encode())
            digest.update(memoryview(values))
            is_empty = False

    points = _default(prim, "points")
    if points is not None:
        digest.update(f"points {len(points)}".encode())
        is_empty = False
    return () if is_empty else (digest.hexdigest(),)


def _uv_sets(prim: Sdf.PrimSpec) -> tuple[str, ...]:
    names: list[str] = []
    for attribute in prim.attributes:
        if attribute.name.startswith(_PRIMVARS) and attribute.typeName.role == Sdf.ValueRoleNames.TextureCoordinate:
            names.append(attribute.name.removeprefix(_PRIMVARS))
    return tuple(sorted(names))


def _joints(prim: Sdf.PrimSpec) -> tuple[str, ...]:
    joints = _default(prim, "joints")
    return () if joints is None else tuple(joints)


def _default(prim: Sdf.PrimSpec, name: str) -> Vt.IntArray | Vt.TokenArray | Vt.Vec3fArray | None:
    attribute = prim.attributes.get(name)
    if attribute is None or isinstance(attribute.default, Sdf.ValueBlock):
        return None
    return attribute.default


def _to_usd(names_by_place: Names) -> dict[str, Vt.StringArray]:
    return {place: Vt.StringArray(names) for place, names in names_by_place.items()}


def _from_usd(names_by_place: dict[str, Vt.StringArray]) -> Names:
    return {place: tuple(names) for place, names in names_by_place.items()}

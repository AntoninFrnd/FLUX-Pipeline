"""Remove from a layer what a department must not carry.

Works on the prim specs, not on a composed stage: every variant is cleaned, not only the selected one.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from enum import IntEnum

from pxr import Sdf

from flux_usd.core.departments import GEOMETRY, GROUPS, LOD_SET, RETIRED_VARIANTS, Department, belongs
from flux_usd.core.reports import Removal

# Applied schemas that only make sense with their properties: they leave with them.
_SCHEMA_PROPERTIES = {
    "MaterialBindingAPI": ("material:binding",),
    "SkelBindingAPI": ("skel", "primvars:skel"),
    "CollectionAPI": ("collection",),
}
# Prims of another department that may receive an opinion; a light or a camera never does.
_WRITABLE_TYPES = GROUPS | GEOMETRY | {"GeomSubset", "Skeleton"}
# All an `over` keeps besides its properties. Its references go: they would bring the geometry back.
_OVER_METADATA = frozenset({"specifier", "typeName", "apiSchemas", "variantSelection", "variantSetNames"})
_TRANSFORM = ("xformOp", "xformOpOrder")
_TOPOLOGY = ("curveVertexCounts", "faceVertexCounts", "faceVertexIndices")


class _Content(IntEnum):
    """What is left on a prim and below it."""

    NOTHING = 0
    OPINIONS = 1
    """Only opinions on the prims of another department."""
    OWNED = 2
    """At least one prim that belongs to the department."""


def remove_foreign_content(layer: Sdf.Layer, department: Department) -> list[Removal]:
    """Edit *layer* so it holds only what *department* publishes; returns what left."""
    cleaning = _ContentCleaning(layer, department)
    for root in list(layer.rootPrims):
        if cleaning.clean_prim(root) is _Content.NOTHING:
            del layer.rootPrims[root.name]
    return cleaning.removed


def prim_types(layer: Sdf.Layer) -> dict[Sdf.Path, str]:
    """The type of every prim of *layer*, read through its variants, where a prim is often an `over` with no type."""
    types: dict[Sdf.Path, str] = {}

    def collect(path: Sdf.Path) -> None:
        if not path.IsPrimPath():
            return
        plain_path = path.StripAllVariantSelections()
        types[plain_path] = types.get(plain_path) or layer.GetPrimAtPath(path).typeName

    layer.Traverse(Sdf.Path.absoluteRootPath, collect)
    return types


class _ContentCleaning:
    def __init__(self, layer: Sdf.Layer, department: Department) -> None:
        self.removed: list[Removal] = []
        self._layer = layer
        self._department = department
        self._types = prim_types(layer)

    def clean_prim(self, prim: Sdf.PrimSpec) -> _Content:
        """Clean *prim* and everything below it; the caller deletes it when nothing is left."""
        had_children = bool(prim.nameChildren)
        content = max(self._clean_children(prim), self._clean_variants(prim))

        prim_type = self._types.get(prim.path.StripAllVariantSelections(), "")
        # Nested SkelRoots are not supported by UsdSkel, and only the root of the asset can be one.
        if prim_type == "SkelRoot":
            prim_type = "Xform"
            prim.typeName = "Xform"

        if prim_type in self._department.keeps:
            self._clean_kept_prim(prim)
            is_emptied_group = prim_type in GROUPS and had_children and content is _Content.NOTHING
            return _Content.NOTHING if is_emptied_group else _Content.OWNED

        return self._reduce_to_opinions(prim, prim_type, content)

    def _clean_children(self, prim: Sdf.PrimSpec) -> _Content:
        content = _Content.NOTHING
        for child in list(prim.nameChildren):
            child_content = self.clean_prim(child)
            if child_content is _Content.NOTHING:
                del prim.nameChildren[child.name]
            content = max(content, child_content)
        return content

    def _clean_variants(self, prim: Sdf.PrimSpec) -> _Content:
        content = _Content.NOTHING
        for set_name in list(prim.variantSets.keys()):
            set_content = _Content.NOTHING
            for variant in list(prim.variantSets[set_name].variants.values()):
                set_content = max(set_content, self.clean_prim(variant.primSpec))

            # An empty menu would offer choices that change nothing.
            if set_content is _Content.NOTHING:
                del prim.variantSets[set_name]
                prim.variantSetNameList.RemoveItemEdits(set_name)
                if set_name in prim.variantSelections:
                    del prim.variantSelections[set_name]
            content = max(content, set_content)
        return content

    def _clean_kept_prim(self, prim: Sdf.PrimSpec) -> None:
        for name in list(prim.properties.keys()):
            if belongs(name, self._department.drops):
                self._remove_property(prim, name)
        self._freeze(prim)
        _drop_orphan_schemas(prim, keeps_others=True)

    def _reduce_to_opinions(self, prim: Sdf.PrimSpec, prim_type: str, content: _Content) -> _Content:
        """Turn a prim of another department into an `over` that holds only what this department writes on it."""
        kept_names = self._written_properties(prim) if prim_type in _WRITABLE_TYPES else set[str]()
        if prim_type not in GROUPS:
            self.removed.append(Removal(str(prim.path), prim_type))
        content = max(content, _Content.OPINIONS if kept_names else _Content.NOTHING)
        if content is _Content.NOTHING:
            return content

        is_parent = content is _Content.OWNED
        if is_parent and self._department.keeps_parent_transforms:
            kept_names |= {prop.name for prop in prim.properties if belongs(prop.name, _TRANSFORM)}
        for name in list(prim.properties.keys()):
            if name in kept_names:
                continue
            # A group or a mesh is expected here; a property left on an `over` is not.
            if prim_type:
                del prim.properties[name]
            else:
                self._remove_property(prim, name)

        retired = prim.customData.get(RETIRED_VARIANTS)
        for key in list(prim.ListInfoKeys()):
            if key not in _OVER_METADATA:
                prim.ClearInfo(key)
        if retired:
            prim.customData = {RETIRED_VARIANTS: retired}
        self._drop_foreign_choices(prim)
        if not is_parent:
            prim.specifier = Sdf.SpecifierOver
        # A group above a kept prim keeps its type, without it USD would ignore its transform.
        if not is_parent or prim_type not in GROUPS:
            prim.ClearInfo("typeName")

        self._freeze(prim)
        self._detach_cached_points(prim)
        _drop_orphan_schemas(prim, keeps_others=False)
        return content

    def _drop_foreign_choices(self, prim: Sdf.PrimSpec) -> None:
        """Drop the variants chosen in a menu of another file: they would win over the asset, or the shot casting.

        The LOD stays: a point cache only fits the one it was made on.
        """
        plain_prim = self._layer.GetPrimAtPath(prim.path.StripAllVariantSelections())
        own_sets = {LOD_SET} | set(prim.variantSets.keys()) | set(plain_prim.variantSets.keys() if plain_prim else ())
        for set_name in list(prim.variantSelections.keys()):
            if set_name not in own_sets:
                del prim.variantSelections[set_name]
                self.removed.append(Removal(str(prim.path), f"choice of the variant {set_name}"))

    def _written_properties(self, prim: Sdf.PrimSpec) -> set[str]:
        department = self._department
        names: set[str] = set()
        for prop in prim.properties:
            is_written = belongs(prop.name, department.writes) and not belongs(prop.name, department.drops)
            is_animated = belongs(prop.name, department.writes_animated) and self._has_samples(prop)
            if is_written or is_animated:
                names.add(prop.name)

        # A cache that changes its topology is unreadable without it; Houdini also samples the ones that never change.
        if "points" in names:
            names |= {name for name in _TOPOLOGY if self._changes(prim, name)}
            # Written by a previous cleaning, see _detach_cached_points.
            names |= {"skel:skeleton"} & set(prim.properties.keys())
        return names

    def _detach_cached_points(self, prim: Sdf.PrimSpec) -> None:
        """Empty the skeleton binding of a point cache: the rig of the asset would deform the points a second time."""
        if not self._department.writes_animated or "points" not in prim.properties:
            return
        binding = prim.relationships.get("skel:skeleton") or Sdf.RelationshipSpec(prim, "skel:skeleton", custom=False)
        binding.targetPathList.ClearEditsAndMakeExplicit()

    def _freeze(self, prim: Sdf.PrimSpec) -> None:
        """Replace the time samples of a still department by their first value."""
        if not self._department.is_static:
            return
        for attribute in prim.attributes:
            times = self._layer.ListTimeSamplesForPath(attribute.path)
            if not times:
                continue
            attribute.default = self._layer.QueryTimeSample(attribute.path, times[0])
            attribute.ClearInfo("timeSamples")
            # One sample is how Houdini writes a still value.
            if len(times) > 1:
                self.removed.append(Removal(str(prim.path), f"animation of {attribute.name}"))

    def _remove_property(self, prim: Sdf.PrimSpec, name: str) -> None:
        self.removed.append(Removal(str(prim.path), name))
        del prim.properties[name]

    def _has_samples(self, prop: Sdf.PropertySpec) -> bool:
        return self._layer.GetNumTimeSamplesForPath(prop.path) > 0

    def _changes(self, prim: Sdf.PrimSpec, name: str) -> bool:
        path = prim.path.AppendProperty(name)
        times = self._layer.ListTimeSamplesForPath(path)
        if not times:
            return False
        first = self._layer.QueryTimeSample(path, times[0])
        return any(self._layer.QueryTimeSample(path, time) != first for time in times[1:])


def _drop_orphan_schemas(prim: Sdf.PrimSpec, keeps_others: bool) -> None:
    """Drop the applied schemas whose properties left; the unknown ones stay only when *keeps_others*."""
    if not prim.HasInfo("apiSchemas"):
        return

    def is_kept(schema: str) -> bool:
        families = _SCHEMA_PROPERTIES.get(schema.split(":")[0])
        if families is None:
            return keeps_others
        return any(belongs(prop.name, families) for prop in prim.properties)

    schemas = prim.GetInfo("apiSchemas")
    if schemas.isExplicit:
        kept = Sdf.TokenListOp.CreateExplicit(list(filter(is_kept, schemas.explicitItems)))
    else:
        kept = Sdf.TokenListOp.Create(
            list(filter(is_kept, schemas.prependedItems)),
            list(filter(is_kept, schemas.appendedItems)),
            list(schemas.deletedItems),
        )
    if kept == Sdf.TokenListOp():
        prim.ClearInfo("apiSchemas")
    else:
        prim.SetInfo("apiSchemas", kept)

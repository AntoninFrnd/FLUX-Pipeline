"""Bring everything under one prim, the root of the entity, and keep every link between the prims."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pxr import Sdf

from flux_usd.core.departments import GEOMETRY, GROUPS
from flux_usd.core.reports import Removal, UsdFileError
from flux_usd.services.format.content import prim_types

# Everything goes through this name first: the final one may already be used inside the file.
_TEMPORARY_ROOT = Sdf.Path("/__fluxRoot")
# A lone Scope is a shelf (the materials of Houdini), not the entity: it goes under the root.
_ROOT_TYPES = (GROUPS | {"SkelRoot", "Camera"}) - {"Scope"}


def root_path(prim: str) -> Sdf.Path:
    """The path of the root: `/hero` for `hero`, `/assets/char/hero01` as it is. Raises ValueError when it has none."""
    if Sdf.Path.IsValidPathString(prim):
        path = Sdf.Path(prim).MakeAbsolutePath(Sdf.Path.absoluteRootPath)
        if path.IsPrimPath() and not path.ContainsPrimVariantSelection():
            return path
    raise ValueError(f"not a valid prim path: {prim!r}")


def isolate_element(layer: Sdf.Layer, root: Sdf.Path) -> list[Removal]:
    """Drop everything around *root* when *layer* is an export of the shot itself, which has it at its place already.

    The groups above it are emptied too: their transforms would move the other elements of the shot.
    """
    groups = root.GetPrefixes()[:-1]
    if not groups or not layer.GetPrimAtPath(root):
        return []

    removed: list[Removal] = []
    for path in root.GetPrefixes():
        siblings = layer.GetPrimAtPath(path.GetParentPath()).nameChildren
        for sibling in list(siblings):
            if sibling.path != path:
                removed.append(Removal(str(sibling.path), sibling.typeName))
                del siblings[sibling.name]

    for path in groups:
        group = layer.GetPrimAtPath(path)
        for name in list(group.properties.keys()):
            del group.properties[name]
        for key in group.ListInfoKeys():
            if key != "specifier":
                group.ClearInfo(key)
        group.specifier = Sdf.SpecifierOver
    return removed


def geometry_roots(layer: Sdf.Layer) -> set[str]:
    """The root prims that hold visible geometry, instances included but not their hidden sources."""
    roots: set[str] = set()
    sources: set[str] = set()
    for path, prim_type in prim_types(layer).items():
        targets = _internal_arc_targets(layer.GetPrimAtPath(path))
        sources.update(_root_name(target) for target in targets)
        if prim_type in GEOMETRY or targets:
            roots.add(_root_name(path))
    return roots - sources


def gather_under_root(layer: Sdf.Layer, final_root: Sdf.Path, main_roots: set[str]) -> dict[str, str]:
    """Bring all of *layer* under *final_root*; returns the new path of each root prim that moved.

    The only group of *main_roots* is renamed. Otherwise a new root is made above them all: a lone mesh, or several
    groups that must not inherit the transform of one of them.
    """
    is_in_a_group = not final_root.IsRootPrimPath()
    # See isolate_element: nothing else is left.
    if is_in_a_group and layer.GetPrimAtPath(final_root):
        return {}

    roots = {prim.name: prim.typeName for prim in layer.rootPrims}
    main = [root for root in roots if root in main_roots] or list(roots)
    if len(main) == 1 and roots[main[0]] in _ROOT_TYPES:
        moves = {Sdf.Path(f"/{main[0]}"): _TEMPORARY_ROOT}
    else:
        moves: dict[Sdf.Path, Sdf.Path] = {}
        Sdf.PrimSpec(layer, _TEMPORARY_ROOT.name, Sdf.SpecifierDef)
    _move(layer, moves)

    root_prim = layer.GetPrimAtPath(_TEMPORARY_ROOT)
    others: dict[Sdf.Path, Sdf.Path] = {}
    for root in roots:
        if Sdf.Path(f"/{root}") not in moves:
            taken = set(root_prim.nameChildren.keys()) | {path.name for path in others.values()}
            others[Sdf.Path(f"/{root}")] = _TEMPORARY_ROOT.AppendChild(_free_name(root, taken))
    _move(layer, others)

    if is_in_a_group:
        Sdf.CreatePrimInLayer(layer, final_root.GetParentPath())
    _move(layer, {_TEMPORARY_ROOT: final_root})

    moved: dict[str, str] = {}
    for old, temporary in {**moves, **others}.items():
        new = temporary.ReplacePrefix(_TEMPORARY_ROOT, final_root)
        if new != old:
            moved[str(old)] = str(new)
    return moved


def _free_name(name: str, taken: set[str]) -> str:
    candidate = name
    number = 1
    while candidate in taken:
        candidate = f"{name}{number}"
        number += 1
    return candidate


def _move(layer: Sdf.Layer, moves: dict[Sdf.Path, Sdf.Path]) -> None:
    edits = Sdf.BatchNamespaceEdit()
    for old, new in moves.items():
        edits.Add(old, new)
    if not layer.Apply(edits):
        raise UsdFileError(f"cannot move the prims {list(map(str, moves))}")

    def moved(path: Sdf.Path) -> Sdf.Path:
        return _moved_path(path, moves)

    # The edit moves the prims and leaves the paths that point at them.
    for path in _spec_paths(layer):
        spec = layer.GetObjectAtPath(path)
        if isinstance(spec, Sdf.RelationshipSpec):
            spec.targetPathList.ModifyItemEdits(moved)
        elif isinstance(spec, Sdf.AttributeSpec):
            spec.connectionPathList.ModifyItemEdits(moved)
        elif isinstance(spec, Sdf.PrimSpec):
            _retarget_arcs(spec, moves)


def _retarget_arcs(prim: Sdf.PrimSpec, moves: dict[Sdf.Path, Sdf.Path]) -> None:
    def moved(path: Sdf.Path) -> Sdf.Path:
        return _moved_path(path, moves)

    def moved_arc(arc: Sdf.Reference | Sdf.Payload) -> Sdf.Reference | Sdf.Payload:
        # A path with a file is a path inside that file.
        if arc.assetPath:
            return arc
        if isinstance(arc, Sdf.Payload):
            return Sdf.Payload("", moved(arc.primPath), arc.layerOffset)
        return Sdf.Reference("", moved(arc.primPath), arc.layerOffset, arc.customData)

    prim.inheritPathList.ModifyItemEdits(moved)
    prim.specializesList.ModifyItemEdits(moved)
    prim.referenceList.ModifyItemEdits(moved_arc)
    prim.payloadList.ModifyItemEdits(moved_arc)


def _moved_path(path: Sdf.Path, moves: dict[Sdf.Path, Sdf.Path]) -> Sdf.Path:
    for old, new in moves.items():
        if path.HasPrefix(old):
            return path.ReplacePrefix(old, new)
    return path


def _root_name(path: Sdf.Path) -> str:
    return path.GetPrefixes()[0].name


def _internal_arc_targets(prim: Sdf.PrimSpec | None) -> list[Sdf.Path]:
    # None: the prim only exists inside a variant.
    if prim is None:
        return []
    arcs = [*prim.referenceList.GetAddedOrExplicitItems(), *prim.payloadList.GetAddedOrExplicitItems()]
    targets = [arc.primPath for arc in arcs if not arc.assetPath]
    # An empty path is the default prim of this file.
    return [target for target in targets if target]


def _spec_paths(layer: Sdf.Layer) -> list[Sdf.Path]:
    paths: list[Sdf.Path] = []
    layer.Traverse(Sdf.Path.absoluteRootPath, paths.append)
    return paths

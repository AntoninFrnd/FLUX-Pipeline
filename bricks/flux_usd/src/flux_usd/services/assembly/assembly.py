"""Build a decor: copies of assets, placed by the set dressing.

`<file_stem>.usda` is what the shots reference. It only stacks the dressing over `<file_stem>_contents.usda`, the list
of the copies.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

from pxr import Kind, Sdf, Usd

from flux_usd.core.assembly_plan import AssemblyPlan, AssetCopy
from flux_usd.core.reports import BuildReport, Finding, Level, UsdFileError
from flux_usd.infrastructure.usd_files import open_copy, write_layer


def build_assembly(plan: AssemblyPlan, folder: Path) -> BuildReport:
    """Write in *folder* the decor of *plan*. Nothing is written when a file it needs is missing or broken."""
    problems = [*copy_problems(plan.copies), *layer_problems(plan.layers)]
    if problems:
        return BuildReport([], problems)

    contents = _contents_layer(plan)
    warnings = _decor_warnings(plan, contents)
    return BuildReport(_write_decor(plan, contents, folder), warnings)


def _contents_layer(plan: AssemblyPlan) -> Sdf.Layer:
    layer = new_layer(plan.fps, plan.up_axis, plan.meters_per_unit)
    layer.defaultPrim = plan.name
    define_group(layer, f"/{plan.name}", Kind.Tokens.assembly)

    for copy in plan.copies:
        define_group(layer, f"/{plan.name}/{copy.asset_type}", Kind.Tokens.group)
        prim = define_copy(layer, plan.prim_of(copy), copy)
        # Inside a shared decor, the choices made by the shot would be ignored: only the assets are shared.
        prim.instanceable = not copy.is_decor
    return layer


def _entry_layer(plan: AssemblyPlan, contents: str) -> Sdf.Layer:
    """The stack of the decor. *contents* is the path to write for the list of the copies."""
    layer = new_layer(plan.fps, plan.up_axis, plan.meters_per_unit)
    layer.defaultPrim = plan.name
    layer.subLayerPaths = [*map(absolute, plan.layers), contents]
    return layer


def _write_decor(plan: AssemblyPlan, contents: Sdf.Layer, folder: Path) -> list[str]:
    """Write both files of the decor; returns them, the one to open first."""
    entry_file = folder / f"{plan.file_stem}.usda"
    contents_file = folder / f"{plan.file_stem}_contents.usda"
    # The entry last: whoever opens it finds the other one.
    write_layer(contents, folder, contents_file)
    write_layer(_entry_layer(plan, f"./{contents_file.name}"), folder, entry_file)
    return [str(entry_file), str(contents_file)]


def _decor_warnings(plan: AssemblyPlan, contents: Sdf.Layer) -> list[Finding]:
    """What the assembled decor shows, before it is written."""
    decor = open_unloaded(_entry_layer(plan, contents.identifier))
    return list(lost_variants(decor, {plan.prim_of(copy): copy for copy in plan.copies}))


# What follows also serves the shot.


def copy_problems(copies: Iterable[AssetCopy]) -> Iterator[Finding]:
    """The assets that cannot be referenced."""
    for file in dict.fromkeys(copy.file for copy in copies):
        problem = _reading_problem(file)
        if problem:
            yield problem
        elif not open_copy(file).defaultPrim:
            yield Finding(Level.BLOCKING, "defaultPrim", str(file), "no default prim: a reference would load nothing")


def layer_problems(files: Iterable[Path]) -> Iterator[Finding]:
    """The department files that cannot be stacked."""
    for file in files:
        problem = _reading_problem(file)
        if problem:
            yield problem


def _reading_problem(file: Path) -> Finding | None:
    if not file.exists():
        return Finding(Level.BLOCKING, "missingFile", str(file), "the file does not exist")
    try:
        layer = open_copy(file)
    except UsdFileError as exc:
        return Finding(Level.BLOCKING, "unreadable", str(file), str(exc))

    # A pointer to a version that is gone opens as an empty file.
    for path in layer.subLayerPaths:
        if not Path(os.path.normpath(file.parent / path)).exists():
            return Finding(Level.BLOCKING, "missingFile", str(file), f"it reads {path}, which does not exist")
    return None


def open_unloaded(layer: Sdf.Layer) -> Usd.Stage:
    """The stage of *layer* before it is written, without the geometry.

    Opening the written file could answer with an older one that the program has open.
    """
    return Usd.Stage.Open(layer, Usd.Stage.LoadNone)


def lost_variants(stage: Usd.Stage, copies: Mapping[str, AssetCopy]) -> Iterator[Finding]:
    """The choices that the assets do not offer. USD loads nothing for them, not the default. Keys are prim paths."""
    for path, copy in copies.items():
        variant_sets = stage.GetPrimAtPath(path).GetVariantSets()
        for name, choice in copy.variants.items():
            if choice not in variant_sets.GetVariantSet(name).GetVariantNames():
                message = f"{copy.file} has no variant {name}={choice}: this part of the asset is empty"
                yield Finding(Level.WARNING, "lostVariant", path, message)


def new_layer(fps: float, up_axis: str, meters_per_unit: float) -> Sdf.Layer:
    """An empty layer in the units of the project."""
    layer = Sdf.Layer.CreateAnonymous(".usda")
    layer.timeCodesPerSecond = fps
    layer.framesPerSecond = fps
    layer.pseudoRoot.SetInfo("upAxis", up_axis)
    layer.pseudoRoot.SetInfo("metersPerUnit", meters_per_unit)
    return layer


def define_group(layer: Sdf.Layer, path: str, kind: str) -> None:
    """A prim that sorts others. Without a kind on every group, no asset below counts as a model."""
    prim = Sdf.CreatePrimInLayer(layer, path)
    prim.specifier = Sdf.SpecifierDef
    prim.typeName = "Xform"
    prim.kind = kind


def define_copy(layer: Sdf.Layer, path: str, copy: AssetCopy) -> Sdf.PrimSpec:
    """The prim that references the asset of *copy*."""
    prim = Sdf.CreatePrimInLayer(layer, path)
    # No type: it would hide the one of the asset, and a character that is no longer a SkelRoot does not deform.
    prim.specifier = Sdf.SpecifierDef
    # Explicit, not added to a list: the same decor cast by the sequence would be merged with this one.
    prim.referenceList.explicitItems = [Sdf.Reference(absolute(copy.file))]
    for name, choice in copy.variants.items():
        prim.variantSelections[name] = choice
    return prim


def absolute(file: Path) -> str:
    """The path to write in a layer; it becomes relative when the layer is saved."""
    # Not resolve(), which turns a mapped drive into its network address.
    return Path(os.path.abspath(file)).as_posix()

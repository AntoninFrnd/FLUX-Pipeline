"""The layers that the builders write: are their files there, how they start, what they reference."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

from pxr import Kind, Sdf, Usd, UsdGeom

from flux_usd.core.assembly_plan import AssemblyPlan, AssetCopy
from flux_usd.core.departments import RETIRED_VARIANTS
from flux_usd.core.reports import Finding, Level, UsdFileError
from flux_usd.core.shot_plan import ShotPlan
from flux_usd.infrastructure.usd_files import has_relative_path, open_copy

# What an asset or a decor loads on demand, under its file to open.
PAYLOAD_FILE = "payload.usda"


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
        return unreadable_file(file, exc)

    # A pointer to a version that is gone opens as an empty file.
    for path in layer.subLayerPaths:
        if not Path(os.path.normpath(file.parent / path)).exists():
            return Finding(Level.BLOCKING, "missingFile", str(file), f"it reads {path}, which does not exist")
    return None


def unreadable_file(file: Path, error: UsdFileError) -> Finding:
    """The problem of a file that USD cannot open."""
    return Finding(Level.BLOCKING, "unreadable", str(file), str(error))


def other_drive_files(files: Iterable[Path], folder: Path) -> Iterator[Finding]:
    """The files that a layer written in *folder* can only read through an absolute path."""
    for file in dict.fromkeys(files):
        if not has_relative_path(file, folder):
            message = "on another drive than the result: its path is absolute, it breaks on another machine"
            yield Finding(Level.WARNING, "absolutePath", str(file), message)


def open_unloaded(layer: Sdf.Layer) -> Usd.Stage:
    """The stage of *layer* before it is written: the copies inside its decors, but the geometry of no asset.

    Opening the written file could answer with an older one that the program has open.
    """
    stage = Usd.Stage.Open(layer, Usd.Stage.LoadNone)
    # A decor may hold others, only known once it is loaded.
    while decors := _unloaded_decors(stage):
        for decor in decors:
            stage.Load(decor, Usd.LoadWithoutDescendants)
    return stage


def open_masked(entry: Sdf.Layer, paths: list[Sdf.Path]) -> Usd.Stage:
    """The shot of *entry* with these prims alone: the rest of each character stays unread."""
    return Usd.Stage.OpenMasked(entry, Usd.StagePopulationMask(paths))


def _unloaded_decors(stage: Usd.Stage) -> list[Sdf.Path]:
    decors: list[Sdf.Path] = []
    for prim in stage.TraverseAll():
        # One that the shot turns off cannot be loaded.
        if prim.IsActive() and not prim.IsLoaded() and Usd.ModelAPI(prim).GetKind() == Kind.Tokens.assembly:
            decors.append(prim.GetPath())
    return decors


def lost_variants(stage: Usd.Stage, copies: Mapping[str, AssetCopy]) -> Iterator[Finding]:
    """The choices that the assets no longer offer. Keys are prim paths.

    A retired one still loads. For one that is gone USD loads nothing, not the default.
    """
    for path, copy in copies.items():
        asset = stage.GetPrimAtPath(path)
        variant_sets = asset.GetVariantSets()
        retired = asset.GetCustomDataByKey(RETIRED_VARIANTS) or {}
        for name, choice in copy.variants.items():
            if choice in retired.get(name, ()):
                message = f"{copy.file} has retired the variant {name}={choice}: it still loads, no longer maintained"
                yield Finding(Level.WARNING, "retiredVariant", path, message)
            elif choice not in variant_sets.GetVariantSet(name).GetVariantNames():
                message = f"{copy.file} has no variant {name}={choice}: this part of the asset is empty"
                yield Finding(Level.WARNING, "lostVariant", path, message)


def project_metadata(plan: AssemblyPlan | ShotPlan) -> dict[str, object]:
    """The frame rate and the units of the project, as a layer writes them."""
    return {
        "timeCodesPerSecond": plan.fps,
        "framesPerSecond": plan.fps,
        "upAxis": plan.up_axis,
        "metersPerUnit": plan.meters_per_unit,
    }


def new_layer(metadata: Mapping[str, object], default_prim: str = "") -> Sdf.Layer:
    """An empty layer with this *metadata*, which USD only reads on the file that is opened."""
    layer = Sdf.Layer.CreateAnonymous(".usda")
    for key, value in metadata.items():
        layer.pseudoRoot.SetInfo(key, value)
    if default_prim:
        layer.defaultPrim = default_prim
    return layer


def define_copy(layer: Sdf.Layer, path: str, file: str, variants: Mapping[str, str]) -> Sdf.PrimSpec:
    """The prim that references the asset of *file*, a path as a layer writes it."""
    prim = Sdf.CreatePrimInLayer(layer, path)
    # No type: it would hide the one of the asset, and a character that is no longer a SkelRoot does not deform.
    prim.specifier = Sdf.SpecifierDef
    # Explicit, not added to a list: the same decor cast by the sequence would be merged with this one.
    prim.referenceList.explicitItems = [Sdf.Reference(file)]
    for name, choice in variants.items():
        prim.variantSelections[name] = choice
    return prim


def add_size(root: Sdf.PrimSpec, content: Usd.Stage) -> None:
    """The box drawn while the payload of *root* is not loaded: *content* at rest, with its default variants."""
    model = UsdGeom.ModelAPI(content.GetPrimAtPath(root.path))
    # An asset that is not loaded in *content* gives its own box.
    cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), UsdGeom.Imageable.GetOrderedPurposeTokens(), useExtentsHint=True)

    root.SetInfo("apiSchemas", Sdf.TokenListOp.Create(prependedItems=["GeomModelAPI"]))
    extents = Sdf.AttributeSpec(root, UsdGeom.Tokens.extentsHint, Sdf.ValueTypeNames.Float3Array)
    extents.default = model.ComputeExtentsHint(cache)


def absolute(file: Path) -> str:
    """The path to write in a layer; it becomes relative when the layer is saved."""
    # Not resolve(), which turns a mapped drive into its network address.
    return Path(os.path.abspath(file)).as_posix()

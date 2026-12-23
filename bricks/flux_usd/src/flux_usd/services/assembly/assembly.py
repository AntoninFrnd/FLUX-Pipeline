"""Build a decor: copies of assets, placed by the set dressing.

`<file_stem>.usda` is what the shots reference. It only stacks the dressing over `<file_stem>_contents.usda`, the list
of the copies.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path

from pxr import Kind, Sdf

from flux_usd.core.assembly_plan import AssemblyPlan
from flux_usd.core.reports import BuildReport, Finding
from flux_usd.infrastructure.usd_files import define_group, write_layer
from flux_usd.services.assembly.layers import (
    absolute,
    copy_problems,
    define_copy,
    layer_problems,
    lost_variants,
    new_layer,
    open_unloaded,
    other_drive_files,
    project_metadata,
)


def build_assembly(plan: AssemblyPlan, folder: Path) -> BuildReport:
    """Write in *folder* the decor of *plan*. Nothing is written when a file it needs is missing or broken."""
    problems = [*copy_problems(plan.copies), *layer_problems(plan.layers)]
    if problems:
        return BuildReport([], problems)

    contents = _contents_layer(plan)
    files = [*(copy.file for copy in plan.copies), *plan.layers]
    warnings = [*_decor_warnings(plan, contents), *other_drive_files(files, folder)]
    return BuildReport(_write_decor(plan, contents, folder), warnings)


def _contents_layer(plan: AssemblyPlan) -> Sdf.Layer:
    layer = new_layer(project_metadata(plan), plan.name)
    define_group(layer, Sdf.Path(f"/{plan.name}"), Kind.Tokens.assembly)

    for copy in plan.copies:
        define_group(layer, Sdf.Path(f"/{plan.name}/{copy.asset_type}"))
        prim = define_copy(layer, plan.prim_of(copy), copy)
        # Inside a shared decor, the choices made by the shot would be ignored: only the assets are shared.
        prim.instanceable = not copy.is_decor
    return layer


def _entry_layer(plan: AssemblyPlan, contents: str) -> Sdf.Layer:
    """The stack of the decor. *contents* is the path to write for the list of the copies."""
    layer = new_layer(project_metadata(plan), plan.name)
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

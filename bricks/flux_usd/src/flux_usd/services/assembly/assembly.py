"""Build a decor: copies of assets, placed by the set dressing.

`<file_stem>.usda` is what the shots reference. Like an asset, it loads `payload.usda`, which stacks the dressing over
`contents.usda`, the list of the copies.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path

from pxr import Kind, Sdf, Usd, UsdGeom

from flux_usd.core.assembly_plan import AssemblyPlan
from flux_usd.core.reports import BuildReport, Finding
from flux_usd.infrastructure.usd_files import define_group, write_layer
from flux_usd.services.assembly.layers import (
    PAYLOAD_FILE,
    absolute,
    add_size,
    copy_problems,
    define_copy,
    layer_problems,
    lost_variants,
    new_layer,
    open_unloaded,
    other_drive_files,
    project_metadata,
)

_CONTENTS_FILE = "contents.usda"


def build_assembly(plan: AssemblyPlan, folder: Path) -> BuildReport:
    """Write in *folder* the decor of *plan*. Nothing is written when a file it needs is missing or broken."""
    problems = [*copy_problems(plan.copies), *layer_problems(plan.layers)]
    if problems:
        return BuildReport([], problems)

    contents = _contents_layer(plan)
    files = [*(copy.file for copy in plan.copies), *plan.layers]
    # Its stage is closed before the files are written: writing makes the paths of the contents relative.
    entry, lost = _entry_layer(plan, contents)
    return BuildReport(_write_decor(plan, entry, contents, folder), [*lost, *other_drive_files(files, folder)])


def _contents_layer(plan: AssemblyPlan) -> Sdf.Layer:
    layer = new_layer(project_metadata(plan), plan.name)
    define_group(layer, Sdf.Path(f"/{plan.name}"), Kind.Tokens.assembly)

    for copy in plan.copies:
        define_group(layer, Sdf.Path(f"/{plan.name}/{copy.asset_type}"))
        prim = define_copy(layer, plan.prim_of(copy), absolute(copy.file), copy.variants)
        # Inside a shared decor, the choices made by the shot would be ignored: only the assets are shared.
        prim.instanceable = not copy.is_decor
    return layer


def _payload_layer(plan: AssemblyPlan, contents: str) -> Sdf.Layer:
    """The stack of the decor. *contents* is the path to write for the list of the copies."""
    layer = new_layer(project_metadata(plan), plan.name)
    layer.subLayerPaths = [*map(absolute, plan.layers), contents]
    return layer


def _entry_layer(plan: AssemblyPlan, contents: Sdf.Layer) -> tuple[Sdf.Layer, list[Finding]]:
    """What is known of the decor before it is loaded, and the variants that its assets have lost."""
    decor = open_unloaded(_payload_layer(plan, contents.identifier))
    lost = list(lost_variants(decor, {plan.prim_of(copy): copy for copy in plan.copies}))
    _load_instancers(decor)

    layer = new_layer(project_metadata(plan), plan.name)
    define_group(layer, Sdf.Path(f"/{plan.name}"), Kind.Tokens.assembly)
    root = layer.GetPrimAtPath(f"/{plan.name}")
    root.payloadList.Prepend(Sdf.Payload(f"./{PAYLOAD_FILE}"))
    add_size(root, decor)
    return layer, lost


def _load_instancers(decor: Usd.Stage) -> None:
    """Load what the scattered stones and plants are made of: without it they count for nothing in the size."""
    instancers = filter(UsdGeom.PointInstancer, decor.TraverseAll())
    for path in [instancer.GetPath() for instancer in instancers]:
        decor.Load(path)


def _write_decor(plan: AssemblyPlan, entry: Sdf.Layer, contents: Sdf.Layer, folder: Path) -> list[str]:
    """Write every file of the decor; returns them, the one to open first."""
    entry_file = folder / f"{plan.file_stem}.usda"
    payload_file = folder / PAYLOAD_FILE
    contents_file = folder / _CONTENTS_FILE
    # The entry last: whoever opens it finds the others.
    write_layer(contents, folder, contents_file)
    write_layer(_payload_layer(plan, f"./{_CONTENTS_FILE}"), folder, payload_file)
    write_layer(entry, folder, entry_file)
    return [str(entry_file), str(payload_file), str(contents_file)]

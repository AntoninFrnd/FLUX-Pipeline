"""Say what a USD file holds, before an import or a publish."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path

from pxr import Usd, UsdGeom, UsdShade, UsdSkel

from flux_usd.core.reports import FileSummary
from flux_usd.infrastructure.usd_files import compose, external_files, open_copy


def inspect_file(file: Path) -> FileSummary:
    """Read *file* and the files it reads; a small file that only points at another one shows the content of that one.

    Raises UsdFileError when *file* is not readable.
    """
    stage = compose(file)
    root = stage.GetDefaultPrim()

    return FileSummary(
        path=str(file),
        root_prims=[prim.GetName() for prim in stage.GetPseudoRoot().GetAllChildren()],
        default_prim=root.GetName() if root else "",
        kind=Usd.ModelAPI(root).GetKind() if root else "",
        up_axis=str(UsdGeom.GetStageUpAxis(stage)),
        meters_per_unit=UsdGeom.GetStageMetersPerUnit(stage),
        fps=stage.GetTimeCodesPerSecond(),
        has_written_fps=stage.HasAuthoredMetadata("timeCodesPerSecond") or stage.HasAuthoredMetadata("framesPerSecond"),
        frame_range=_frame_range(stage),
        meshes=_paths_of(stage, UsdGeom.Mesh),
        skeletons=_paths_of(stage, UsdSkel.Skeleton),
        materials=_paths_of(stage, UsdShade.Material),
        cameras=_paths_of(stage, UsdGeom.Camera),
        external_files=external_files(open_copy(file), file.parent),
    )


def _paths_of(stage: Usd.Stage, schema: type) -> list[str]:
    paths = [prim.GetPath() for prim in stage.TraverseAll() if prim.IsA(schema)]
    return [str(path) for path in paths]


def _frame_range(stage: Usd.Stage) -> tuple[float, float] | None:
    times: set[float] = set()
    for layer in stage.GetUsedLayers():
        times.update(layer.ListAllTimeSamples())
    return (min(times), max(times)) if times else None

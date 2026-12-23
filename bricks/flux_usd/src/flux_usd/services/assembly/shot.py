"""Build a shot: its casting, and the layers of the departments stacked in the order of `SHOT_ORDER`.

`<file_stem>.usda` only stacks. The copies are in `<file_stem>_casting.usda`, and a department that works element by
element has a small file with its name, which stacks the file of each element: two characters are published apart.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Iterator
from itertools import chain
from pathlib import Path

from pxr import Sdf, Usd

from flux_usd.core.reports import BuildReport, Finding, Level
from flux_usd.core.shot_plan import SHOT_ORDER, Content, Element, ShotPlan
from flux_usd.infrastructure.usd_files import compose, define_group, write_layer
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

_Stages = dict[Element, Usd.Stage]


def build_shot(plan: ShotPlan, folder: Path) -> BuildReport:
    """Write in *folder* the shot of *plan*. Nothing is written when a file it needs is missing or broken."""
    problems = [*copy_problems(plan.copies), *layer_problems(_department_files(plan))]
    if problems:
        return BuildReport([], problems)

    # Kept open for the whole build: the prims read from a stage die with it.
    stages = {element: compose(element.file) for element in _elements(plan)}
    problems = list(_misplaced_elements(stages))
    if problems:
        return BuildReport([], problems)

    generated = _generated_layers(plan, stages)
    files = [*(copy.file for copy in plan.copies), *_department_files(plan)]
    warnings = [
        *_shot_warnings(plan, generated),
        *_unplaced_animations(plan, stages),
        *other_drive_files(files, folder),
    ]
    return BuildReport(_write_shot(plan, generated, folder), warnings)


def _department_files(plan: ShotPlan) -> list[Path]:
    files = list(chain.from_iterable(plan.layers.values()))
    return files + [element.file for element in _elements(plan)]


def _elements(plan: ShotPlan) -> list[Element]:
    return list(chain.from_iterable(plan.elements.values()))


def _misplaced_elements(stages: _Stages) -> Iterator[Finding]:
    for element, stage in stages.items():
        if not stage.GetPrimAtPath(element.prim):
            message = f"nothing at {element.prim}: the file must hold the element at its path in the shot"
            yield Finding(Level.BLOCKING, "misplaced", str(element.file), message)


def _generated_layers(plan: ShotPlan, stages: _Stages) -> dict[str, Sdf.Layer]:
    """The layers made for this shot, by department."""
    layers = {"casting": _casting_layer(plan)}
    for department, elements in plan.elements.items():
        layers[department] = _elements_layer(plan, elements, stages)
    return layers


def _casting_layer(plan: ShotPlan) -> Sdf.Layer:
    layer = new_layer(project_metadata(plan))
    for copy in plan.copies:
        path = plan.prim_of(copy)
        for group in Sdf.Path(path).GetParentPath().GetPrefixes():
            define_group(layer, group)
        # Not shared like in a decor: the departments of the shot write inside the assets.
        define_copy(layer, path, copy)

    for removed in plan.removed:
        Sdf.CreatePrimInLayer(layer, removed).active = False
    return layer


def _elements_layer(plan: ShotPlan, elements: tuple[Element, ...], stages: _Stages) -> Sdf.Layer:
    layer = new_layer(project_metadata(plan))
    layer.subLayerPaths = [absolute(element.file) for element in elements]

    for element in elements:
        if stages[element].GetPrimAtPath(element.prim).GetAllChildren():
            # A copy of a decor is shared, and what is written inside a shared copy is ignored.
            Sdf.CreatePrimInLayer(layer, element.prim).instanceable = False
    return layer


def _entry_layer(plan: ShotPlan, generated: dict[str, str]) -> Sdf.Layer:
    """The stack of the shot. *generated* gives the path to write for each layer made for it."""
    paths: list[str] = []
    for department in SHOT_ORDER:
        if department in generated:
            paths.append(generated[department])
        paths.extend(map(absolute, plan.layers.get(department, ())))

    layer = new_layer(project_metadata(plan))
    layer.startTimeCode, layer.endTimeCode = plan.frame_range
    layer.subLayerPaths = paths
    return layer


def _write_shot(plan: ShotPlan, generated: dict[str, Sdf.Layer], folder: Path) -> list[str]:
    """Write every file of the shot; returns them, the one to open first."""
    entry_file = folder / f"{plan.file_stem}.usda"
    names = {department: f"{plan.file_stem}_{department}.usda" for department in generated}
    # The entry last: whoever opens it finds the others.
    for department, layer in generated.items():
        write_layer(layer, folder, folder / names[department])
    entry = _entry_layer(plan, {department: f"./{name}" for department, name in names.items()})
    write_layer(entry, folder, entry_file)
    return [str(entry_file), *(str(folder / name) for name in names.values())]


def _shot_warnings(plan: ShotPlan, generated: dict[str, Sdf.Layer]) -> list[Finding]:
    """What the assembled shot shows, before it is written."""
    entry = _entry_layer(plan, {department: layer.identifier for department, layer in generated.items()})
    shot = open_unloaded(entry)
    copies = {plan.prim_of(copy): copy for copy in plan.copies}
    return [*lost_variants(shot, copies), *_missing_elements(plan, shot)]


def _missing_elements(plan: ShotPlan, shot: Usd.Stage) -> Iterator[Finding]:
    for element in _elements(plan):
        prim = shot.GetPrimAtPath(element.prim)
        if not (prim and prim.IsActive() and prim.IsDefined()):
            message = f"{element.prim} is not in the shot: this file shows nothing"
            yield Finding(Level.WARNING, "notCast", str(element.file), message)


def _unplaced_animations(plan: ShotPlan, stages: _Stages) -> Iterator[Finding]:
    for department, elements in plan.elements.items():
        if SHOT_ORDER[department] is not Content.REPLACING_ELEMENTS:
            continue
        for element in elements:
            root = stages[element].GetPrimAtPath(element.prim)
            if not root.HasAttribute("xformOpOrder"):
                message = "no transform on the root: the position of the layout is added to the animation"
                yield Finding(Level.WARNING, "noRootTransform", str(element.file), message)

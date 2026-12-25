"""Build a shot: its casting, and the layers of the departments stacked in the order of `SHOT_ORDER`.

`<file_stem>.usda` only stacks. The copies are in `casting.usda`, which reads one small file per asset in `casting/`:
that folder tells which assets the shot uses. A department that works element by element has a small file with its name,
which stacks the file of each element: two characters are published apart.
An element in one file per image adds two more, see `sequences.py`.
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
from flux_usd.core.shot_plan import SHOT_ORDER, Content, Element, ShotPlan, shot_prim_of
from flux_usd.infrastructure.usd_files import compose, define_group, open_copy, write_layer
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
from flux_usd.services.assembly.render import RENDER_SETTINGS
from flux_usd.services.assembly.sequences import (
    Sequence,
    is_sequence,
    open_sequence,
    play_images,
    sequence_warnings,
)
from flux_usd.services.assembly.shot_fitting import check_cached_lods, check_still_hair
from flux_usd.services.assembly.shot_skeletons import check_joints, connect_to_rig, release_cached_points

# The files of the cast assets, beside the shot.
CASTING_FOLDER = "casting"

_Stages = dict[Element, Usd.Stage]
_Sequences = dict[Element, Sequence]
_CastAssets = dict[Path, Sdf.Layer]


def build_shot(plan: ShotPlan, folder: Path) -> BuildReport:
    """Write in *folder* the shot of *plan*. Nothing is written when a file it needs is missing or broken."""
    files = _department_files(plan)
    sequences, broken_sequences = _open_sequences(plan, folder)
    single_files = [file for file in files if not is_sequence(file)]
    problems = [*copy_problems(plan.copies), *layer_problems(single_files), *broken_sequences]
    if problems:
        return BuildReport([], problems)

    # Kept open for the whole build: the prims read from a stage die with it.
    stages: _Stages = {}
    for element in _elements(plan):
        sequence = sequences.get(element)
        stages[element] = Usd.Stage.Open(sequence.topology) if sequence else compose(element.file)
    problems = list(_misplaced_elements(stages))
    if problems:
        return BuildReport([], problems)

    assets = _cast_asset_layers(plan)
    generated = _generated_layers(plan, assets, stages, sequences)
    warnings = [
        *_connect_and_check(plan, generated, stages),
        *_unplaced_animations(plan, stages),
        *other_drive_files([*(copy.file for copy in plan.copies), *files], folder),
    ]
    for element, sequence in sequences.items():
        warnings += sequence_warnings(element.file, sequence, plan.frame_range)
    return BuildReport(_write_shot(plan, generated, assets, sequences, folder), warnings)


def _department_files(plan: ShotPlan) -> list[Path]:
    files = list(chain.from_iterable(plan.layers.values()))
    return files + [element.file for element in _elements(plan)]


def _elements(plan: ShotPlan) -> list[Element]:
    return list(chain.from_iterable(plan.elements.values()))


def _open_sequences(plan: ShotPlan, folder: Path) -> tuple[_Sequences, list[Finding]]:
    sequences: _Sequences = {}
    problems: list[Finding] = []
    names: list[str] = []
    for department, elements in plan.elements.items():
        for element in elements:
            if not is_sequence(element.file):
                continue
            # The department too: the cloth and the effect of one character are two sets of clips on the same prim.
            name = _free_name(f"{department}_{Sdf.Path(element.prim).name}", names)
            names.append(name)
            sequence = open_sequence(element.file, name, folder / name)
            if isinstance(sequence, Sequence):
                sequences[element] = sequence
            else:
                problems.append(sequence)
    return sequences, problems


def _free_name(name: str, taken: list[str]) -> str:
    candidate = name
    number = 2
    while candidate in taken:
        candidate = f"{name}_{number}"
        number += 1
    return candidate


def _misplaced_elements(stages: _Stages) -> Iterator[Finding]:
    for element, stage in stages.items():
        if not stage.GetPrimAtPath(element.prim):
            message = f"nothing at {element.prim}: the file must hold the element at its path in the shot"
            yield Finding(Level.BLOCKING, "misplaced", str(element.file), message)


def _generated_layers(
    plan: ShotPlan, assets: _CastAssets, stages: _Stages, sequences: _Sequences
) -> dict[str, Sdf.Layer]:
    """The layers made for this shot, by department."""
    layers = {"casting": _casting_layer(plan, assets)}
    for department, elements in plan.elements.items():
        layers[department] = _elements_layer(plan, elements, stages, sequences)
    return layers


def _cast_asset_layers(plan: ShotPlan) -> _CastAssets:
    """For each asset of the casting, a file that only references it."""
    assets: _CastAssets = {}
    for copy in plan.copies:
        if copy.file not in assets:
            root = open_copy(copy.file).defaultPrim
            layer = new_layer(project_metadata(plan), root)
            define_copy(layer, f"/{root}", absolute(copy.file), {})
            assets[copy.file] = layer
    return assets


def _casting_layer(plan: ShotPlan, assets: _CastAssets) -> Sdf.Layer:
    layer = new_layer(project_metadata(plan))
    for copy in plan.copies:
        path = shot_prim_of(copy)
        for group in Sdf.Path(path).GetParentPath().GetPrefixes():
            define_group(layer, group)
        # Not shared like in a decor: the departments of the shot write inside the assets.
        # The file of the asset is not on disk yet: its path replaces it when the shot is written.
        define_copy(layer, path, assets[copy.file].identifier, copy.variants)

    for removed in plan.removed:
        Sdf.CreatePrimInLayer(layer, removed).active = False
    return layer


def _elements_layer(plan: ShotPlan, elements: tuple[Element, ...], stages: _Stages, sequences: _Sequences) -> Sdf.Layer:
    layer = new_layer(project_metadata(plan))
    for element in elements:
        sequence = sequences.get(element)
        # The topology is not on disk yet: its path replaces it when the shot is written.
        path = sequence.topology.identifier if sequence else absolute(element.file)
        if path not in layer.subLayerPaths:
            layer.subLayerPaths.append(path)
        if sequence:
            play_images(Sdf.CreatePrimInLayer(layer, element.prim), sequence)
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
    if plan.layers.get("render"):
        # What Solaris and usdview render with when nothing else is asked.
        layer.pseudoRoot.SetInfo("renderSettingsPrimPath", RENDER_SETTINGS)
    return layer


def _write_shot(
    plan: ShotPlan, generated: dict[str, Sdf.Layer], assets: _CastAssets, sequences: _Sequences, folder: Path
) -> list[str]:
    """Write every file of the shot; returns them, the one to open first."""
    entry_file = folder / f"{plan.file_stem}.usda"
    names = {department: f"{department}.usda" for department in generated}
    small_files = [
        *_write_cast_assets(generated["casting"], assets, folder),
        *_write_sequences(generated, sequences, folder),
    ]
    # The entry last: whoever opens it finds the others.
    for department, layer in generated.items():
        write_layer(layer, folder, folder / names[department])
    entry = _entry_layer(plan, {department: f"./{name}" for department, name in names.items()})
    write_layer(entry, folder, entry_file)
    return [str(entry_file), *(str(folder / name) for name in names.values()), *map(str, small_files)]


def _write_cast_assets(casting: Sdf.Layer, assets: _CastAssets, folder: Path) -> list[Path]:
    """Write the file of each cast asset, named like the file of the asset, and make *casting* read them."""
    files: list[Path] = []
    names: list[str] = []
    for asset, layer in assets.items():
        name = _free_name(asset.stem, names)
        names.append(name)
        file = folder / CASTING_FOLDER / f"{name}.usda"
        file.parent.mkdir(parents=True, exist_ok=True)
        casting.UpdateCompositionAssetDependency(layer.identifier, absolute(file))
        write_layer(layer, folder, file)
        files.append(file)
    return files


def _write_sequences(generated: dict[str, Sdf.Layer], sequences: _Sequences, folder: Path) -> list[Path]:
    """Write the small files of each sequence, and make the *generated* layers read them."""
    files: list[Path] = []
    for sequence in sequences.values():
        for layer in generated.values():
            layer.UpdateCompositionAssetDependency(sequence.topology.identifier, absolute(sequence.topology_file))
        write_layer(sequence.topology, folder, sequence.topology_file)
        write_layer(sequence.manifest, folder, sequence.manifest_file)
        files += [sequence.topology_file, sequence.manifest_file]
    return files


def _connect_and_check(plan: ShotPlan, generated: dict[str, Sdf.Layer], stages: _Stages) -> list[Finding]:
    """Bind the rigs to their animations, then say what the assembled shot shows, before it is written."""
    entry = _entry_layer(plan, {department: layer.identifier for department, layer in generated.items()})
    shot = open_unloaded(entry)
    layers = _layer_of_each(plan, generated)
    connected = connect_to_rig(entry, shot, stages, layers)
    release_cached_points(entry, stages, layers)
    copies = {shot_prim_of(copy): copy for copy in plan.copies}
    return [
        *lost_variants(shot, copies),
        *_missing_elements(plan, shot),
        *check_cached_lods(entry, shot, stages),
        *check_joints(entry, shot, stages, connected),
        *check_still_hair(entry, plan.elements.get("animation", ()), stages),
    ]


def _layer_of_each(plan: ShotPlan, generated: dict[str, Sdf.Layer]) -> dict[Element, Sdf.Layer]:
    layers: dict[Element, Sdf.Layer] = {}
    for department, elements in plan.elements.items():
        layers.update(dict.fromkeys(elements, generated[department]))
    return layers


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

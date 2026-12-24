"""An element published as one file per image, `smoke.####.usd`: the shot reads it as USD value clips.

USD then opens only the images it shows. Two small files are written beside the shot: the topology says which prims
exist, the manifest which of their values come from the images. The images themselves are never copied.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from pxr import Sdf, UsdUtils, Vt

from flux_usd.core.reports import Finding, Level, UsdFileError
from flux_usd.infrastructure.usd_files import open_anchored
from flux_usd.services.assembly.layers import absolute, unreadable_file
from flux_usd.services.format.content import prim_types

_IMAGE_NUMBER = re.compile("#+")


@dataclass(frozen=True)
class Sequence:
    """The images of one element, and what they have in common."""

    name: str
    """Name of its set of clips: two effects may share a prim."""
    images: dict[int, Path]
    """The file of each image, in order."""
    topology: Sdf.Layer
    manifest: Sdf.Layer
    topology_file: Path
    manifest_file: Path
    has_same_prims: bool
    """False when a prim comes or goes: one that is in none of the opened images is unknown."""


def is_sequence(file: Path) -> bool:
    """True when *file* stands for one file per image: the `####` of its name is the image number."""
    return "#" in file.name


def open_sequence(file: Path, name: str, stem: Path) -> Sequence | Finding:
    """The images of *file*, or what stops the shot. The names of its two small files start with *stem*.

    Only the first, the middle and the last image are opened: a heavy effect has hundreds of them.
    """
    images = _find_images(file)
    if not images:
        return Finding(Level.BLOCKING, "missingFile", str(file), "no image of this sequence exists")

    numbers = list(images)
    holes = sorted(set(range(numbers[0], numbers[-1] + 1)) - images.keys())
    if holes:
        others = f" and {len(holes) - 1} more" if len(holes) > 1 else ""
        message = f"no image {holes[0]}{others}: the shot would show the one before"
        return Finding(Level.BLOCKING, "missingImage", str(file), message)

    samples: list[Sdf.Layer] = []
    for number in sorted({numbers[0], numbers[len(numbers) // 2], numbers[-1]}):
        try:
            samples.append(open_anchored(images[number]))
        except UsdFileError as exc:
            return unreadable_file(images[number], exc)

    prims = [set(types) for types in map(prim_types, samples)]
    topology, manifest = _split_values(samples)
    return Sequence(
        name=name,
        images=images,
        topology=topology,
        manifest=manifest,
        topology_file=stem.with_name(f"{stem.name}_topology.usda"),
        manifest_file=stem.with_name(f"{stem.name}_manifest.usda"),
        has_same_prims=all(found == prims[0] for found in prims),
    )


def sequence_warnings(file: Path, sequence: Sequence, frame_range: tuple[float, float]) -> Iterator[Finding]:
    """What the shot shows wrong of a sequence that it can read."""
    if not sequence.manifest.rootPrims:
        message = "no value of the images has a time: the shot shows the first one all along"
        yield Finding(Level.WARNING, "stillImages", str(file), message)

    if not sequence.has_same_prims:
        message = "prims appear or disappear along the images: one that lasts a few images may not be shown"
        yield Finding(Level.WARNING, "changingPrims", str(file), message)

    first, last = min(sequence.images), max(sequence.images)
    if first > frame_range[0] or last < frame_range[1]:
        message = f"images {first} to {last}, the shot goes from {frame_range[0]:g} to {frame_range[1]:g}: held outside"
        yield Finding(Level.WARNING, "frameRange", str(file), message)


def play_images(prim: Sdf.PrimSpec, sequence: Sequence) -> None:
    """Make *prim* read the images of *sequence*."""
    first, last = min(sequence.images), max(sequence.images)
    files = map(absolute, sequence.images.values())
    clips = dict(prim.GetInfo("clips"))
    clips[sequence.name] = {
        "assetPaths": Sdf.AssetPathArray([Sdf.AssetPath(file) for file in files]),
        "active": Vt.Vec2dArray([(number, index) for index, number in enumerate(sequence.images)]),
        # An image holds its values at its own number.
        "times": Vt.Vec2dArray([(first, first), (last, last)]),
        "primPath": str(prim.path),
        "manifestAssetPath": Sdf.AssetPath(absolute(sequence.manifest_file)),
    }
    prim.SetInfo("clips", clips)


def _find_images(file: Path) -> dict[int, Path]:
    before, after = _IMAGE_NUMBER.split(file.name, maxsplit=1)
    name = re.compile(f"{re.escape(before)}([0-9]+){re.escape(after)}")
    images: dict[int, Path] = {}
    if file.parent.is_dir():
        # One listing of the folder, not one question per image: it may be on a slow network.
        for path in file.parent.iterdir():
            match = name.fullmatch(path.name)
            if match:
                images[int(match[1])] = path
    return dict(sorted(images.items()))


def _split_values(samples: list[Sdf.Layer]) -> tuple[Sdf.Layer, Sdf.Layer]:
    """The topology of the *samples* put together, and the manifest of the values that change."""
    topology, *others = samples
    for other in others:
        UsdUtils.StitchLayers(topology, other)
    manifest = Sdf.Layer.CreateAnonymous(".usda")

    def move_animated(path: Sdf.Path) -> None:
        if not topology.GetNumTimeSamplesForPath(path):
            return
        attribute = topology.GetAttributeAtPath(path)
        Sdf.JustCreatePrimAttributeInLayer(manifest, path, attribute.typeName, attribute.variability)
        attribute.ClearInfo("timeSamples")

    paths: list[Sdf.Path] = []
    topology.Traverse(Sdf.Path.absoluteRootPath, paths.append)
    for path in paths:
        if path.IsPrimPropertyPath():
            move_animated(path)
    topology.ClearStartTimeCode()
    topology.ClearEndTimeCode()
    return topology, manifest

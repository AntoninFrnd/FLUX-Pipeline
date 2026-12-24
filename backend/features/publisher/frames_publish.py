"""Publish images that a farm has already rendered, whoever sent the job: FLUX, Tractor or another tool.

Images already in a version folder of the shot are published where they are. Images from anywhere else are copied into
the next version, under the name of the shot. LIVE then points at the version, like after any publish.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core.publish_store import copy_limits, live_pointer, modif_log, publish_layout
from flux_naming.naming import format_version, parse_version
from flux_publisher import PublishError
from flux_runtime.logs import get_logger

log = get_logger(__name__)

EXTENSION = ".exr"
_SOFT = "tractor"
_MAX_TRIES = 50

Journal = Callable[[str, str, str, Path, str], object]
"""Write the publish in the activity of the project: user, file, project, folder, software."""


@dataclass(frozen=True)
class RenderedFrames:
    """The images of one sequence, without a hole between *first* and *last*."""

    folder: Path
    pattern: str
    """`shot.$F4.exr`: the digit is the padding."""
    first: int
    last: int

    def names(self) -> list[str]:
        return [_frame_name(self.pattern, frame) for frame in range(self.first, self.last + 1)]


@dataclass(frozen=True)
class FramesTarget:
    """The shot that receives the images."""

    project: str
    folder: Path
    """Where the shot keeps the versions of its renders."""
    base: str


def publish_frames(frames: RenderedFrames, target: FramesTarget, note: str, user: str, journal: Journal) -> str:
    """Make *frames* the newest version of *target* and answer its label. PublishError, for the artist, when refused."""
    _check_written(frames)

    version = _version_holding(frames.folder, target.folder)
    if version is None:
        version = _copy_as_version(frames, target)
        pattern = _shot_pattern(target.base, frames.pattern)
    else:
        pattern = frames.pattern
    label = format_version(version)
    if publish_layout.live_version_label(target.folder, target.base, EXTENSION) == label:
        raise PublishError(f"{label} est déjà publiée")

    publish_layout.finalize_rendered_version(
        target.folder, target.base, EXTENSION, version, is_sequence=True, pattern=pattern, user=user
    )
    modif_log.append_log(target.folder, target.base, label, note, user)
    version_folder = publish_layout.sequence_folder(target.folder, target.base, version)
    journal(user, f"{target.base}_{label}{EXTENSION}", target.project, version_folder, _SOFT)
    log.info("Published frames %s-%s of %s as %s", frames.first, frames.last, target.base, label)

    problem = publish_layout.last_problem(target.folder, target.base, EXTENSION, version)
    if problem:
        raise PublishError(problem)
    return label


def _check_written(frames: RenderedFrames) -> None:
    for name in frames.names():
        if (frames.folder / name).stat().st_size == 0:
            raise PublishError(f"Image vide : {name}. Le rendu n'est pas fini ou a échoué, rien n'est publié.")


def _version_holding(folder: Path, versions: Path) -> int | None:
    """The version number of *folder* when it is one of *versions*, None when the images come from elsewhere."""
    if not versions.is_dir() or not os.path.samefile(folder.parent, versions):
        return None
    return parse_version(folder.name)


def _copy_as_version(frames: RenderedFrames, target: FramesTarget) -> int:
    version, folder = _new_version_folder(target.folder)
    live_pointer.start_version(folder, EXTENSION)
    pattern = _shot_pattern(target.base, frames.pattern)
    try:
        for frame in range(frames.first, frames.last + 1):
            source = frames.folder / _frame_name(frames.pattern, frame)
            copy_limits.copy_file(source, folder / _frame_name(pattern, frame))
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)  # Made just above: it holds nothing but this copy.
        raise PublishError(f"Copie des images impossible : {exc}") from exc
    return version


def _new_version_folder(versions: Path) -> tuple[int, Path]:
    """A folder after every other one: a render still running has a folder without images yet."""
    versions.mkdir(parents=True, exist_ok=True)
    for _ in range(_MAX_TRIES):
        numbers = [number for number, _folder in publish_layout.version_dirs(versions)]
        version = max(numbers, default=0) + 1
        folder = versions / format_version(version)
        try:
            folder.mkdir()
        except FileExistsError:
            continue  # Taken by another machine meanwhile.
        return version, folder
    raise PublishError(f"Aucun numéro de version libre dans {versions}")


def _shot_pattern(base: str, pattern: str) -> str:
    return f"{base}.$F{_padding(pattern)}{EXTENSION}"


def _frame_name(pattern: str, frame: int) -> str:
    padding = _padding(pattern)
    return pattern.replace(f"$F{padding}", str(frame).zfill(padding))


def _padding(pattern: str) -> int:
    return int(pattern.split("$F")[1][0])

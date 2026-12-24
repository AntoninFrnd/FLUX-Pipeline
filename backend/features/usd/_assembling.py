"""What the decor and the shot share: find published files, build around a broken one, put the result in place.

An assembled file has one fixed path and carries its own notes in `customLayerData.flux`: a second file could contradict
it. It reads the published files through `live/`, so that a new version reaches it without a rebuild.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import os
import shutil
import threading
import uuid
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict, cast

from core.publish_store import live_pointer
from core.publish_store.live_pointer import TMP_PREFIX
from flux_folders import fps_of
from flux_naming import layout
from flux_naming.constants import LIVE_LABEL, PRODUCT_ASSEMBLY, PRODUCT_COMPONENT
from flux_naming.naming import build_product_filename, get_base_name, project_token
from flux_runtime.files import retry_refused
from flux_usd import BuildReport, Finding, Level, UsdFileError
from pxr import Sdf, Tf

from features.folder_manager import api as folder_manager

MAIN = "main"
DECOR_TYPE = "set"

# The clean departments are always `.usd`, the products made by FLUX are `.usda`.
_EXTENSIONS = (".usd", ".usda")

_PLACING = threading.Lock()


class ProjectSettings(TypedDict):
    """What the settings of the project ask of every USD file, named as in the plans of the brick."""

    fps: float
    up_axis: str
    meters_per_unit: float


@dataclass(frozen=True)
class Published:
    """A file to load, through `live/` or in its version folder."""

    version: str
    file: Path
    content: Path
    """The version file itself: a live file only points to it, and holds no prim."""


@dataclass(frozen=True)
class PublishLine:
    """A folder of versions. With an *element*, only its files: it has its own live version."""

    folder: Path
    base: str
    element: str = ""

    def live(self) -> Published | None:
        """The live file, None when nothing is published."""
        for extension in _EXTENSIONS:
            info = live_pointer.read_live(self.folder, self.base, self._suffix(extension))
            if info is not None:
                # A damaged pointer names no version: it still goes to the build, which says that it cannot be read.
                return Published(info["version"] or LIVE_LABEL, info["target"], info["origin"] or info["target"])
        return None

    def at(self, version: str) -> Published | None:
        """The file of *version*, None when that version does not hold it."""
        for extension in _EXTENSIONS:
            file = self.folder / version / f"{self.base}_{version}{self._suffix(extension)}"
            if file.is_file():
                return Published(version, file, file)
        return None

    def _suffix(self, extension: str) -> str:
        return f"_{self.element}{extension}" if self.element else extension


@dataclass
class SoundBuild:
    """A build that went around the broken files."""

    report: BuildReport
    """Every problem met on the way, not only those of the last try."""
    versions: dict[str, str]
    waiting: dict[str, str] = field(default_factory=dict[str, str])
    """Why a line is not on the version it should show."""


# ── Where things are ───────────────────────────────────────────────────────────


def project_settings(project: Path) -> ProjectSettings:
    """The frame rate and the units of *project*."""
    config = folder_manager.read_project_config(project) or {}
    usd = cast("dict[str, Any]", config.get("usd") or {})
    return {
        "fps": fps_of(config),
        "up_axis": usd.get("up_axis", "Y"),
        "meters_per_unit": usd.get("meters_per_unit", 1.0),
    }


def asset_file(project: Path, asset_type: str, name: str) -> Path:
    """The file to reference for an asset: always the same path, whatever is published in it."""
    product = PRODUCT_ASSEMBLY if asset_type == DECOR_TYPE else PRODUCT_COMPONENT
    tokens = {"project": project_token(project), "type": asset_type, "name": name}
    base = get_base_name(build_product_filename(tokens, product))
    return layout.product_dir(project, tokens, product) / MAIN / f"{base}_{MAIN}.usda"


def not_assembled(copy: str, file: Path) -> Finding:
    """The problem of a *copy* whose asset has no USD yet: it is left out, the rest is built."""
    return Finding(Level.WARNING, "notAssembled", copy, f"left out, its asset has no USD yet: {file.name}")


# ── Build ──────────────────────────────────────────────────────────────────────


def build_around_broken(
    sources: Mapping[str, Published],
    build: Callable[[Mapping[str, Published]], BuildReport],
    replacement: Callable[[str, Published], tuple[str, Published] | None],
) -> SoundBuild:
    """Build with *sources*; a file that blocks gives its place to its *replacement*, or is left out without one.

    One broken file must not stop the work of the others from reaching the result.
    """
    used = dict(sources)
    refused: list[Finding] = []
    waiting: dict[str, str] = {}
    while True:
        report = build(used)
        blocking = {finding.where: finding for finding in report.findings if finding.level is Level.BLOCKING}
        broken = [line for line, published in used.items() if str(published.file) in blocking]
        if not broken:
            versions = {line: published.version for line, published in used.items()}
            return SoundBuild(BuildReport(report.files, refused + report.findings), versions, waiting)

        for line in broken:
            finding = blocking[str(used[line].file)]
            refused.append(finding)
            waiting.setdefault(line, f"{finding.code}: {finding.message}")
            _replace(used, line, replacement(line, used[line]))


def _replace(used: dict[str, Published], line: str, instead: tuple[str, Published] | None) -> None:
    """Swap in place when the line stays: the order of the files is the order of their strength."""
    if instead is None:
        del used[line]
        return
    other_line, published = instead
    if other_line != line:
        del used[line]
    used[other_line] = published


# ── Put in place ───────────────────────────────────────────────────────────────


@contextmanager
def staging_folder(entry: Path) -> Generator[Path, None, None]:
    """A temporary folder where *entry* is built. Raises UsdFileError when something cannot be written."""
    # Beside the final folder, at the same depth: the relative paths are already right. Not a folder of `tempfile`,
    # whose files stay closed to the other artists of a shared drive once moved.
    staging = entry.parent.with_name(f"{TMP_PREFIX}{uuid.uuid4().hex}")
    try:
        staging.mkdir(parents=True)
        yield staging
    except (Tf.ErrorException, OSError) as exc:
        raise UsdFileError(f"{entry} cannot be written: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def put_in_place(files: list[str], entry: Path, is_current: Callable[[], bool]) -> list[str] | None:
    """Move the built *files*, the one to open first, beside *entry*. None when what they were built from has changed.

    Of two builds at the same time in this backend, the last to write has seen everything. Between two workstations
    nothing locks: a choice made while the other one moves its files can be lost.
    """
    entry.parent.mkdir(exist_ok=True)
    with _PLACING:
        if not is_current():
            return None
        # The one to open last: it must never load a file that is not there yet.
        others = [_move(Path(file), entry.parent) for file in files[1:]]
        return [_move(Path(files[0]), entry.parent), *others]


def _move(file: Path, folder: Path) -> str:
    target = folder / file.name
    retry_refused(lambda: os.replace(file, target))
    return str(target)


# ── Notes ──────────────────────────────────────────────────────────────────────


def write_notes(file: Path, notes: Mapping[str, object]) -> None:
    """Write *notes* in a built file, before it is put in place: nobody reads it without them."""
    layer = Sdf.Layer.OpenAsAnonymous(str(file))
    layer.customLayerData = {"flux": dict(notes)}
    layer.Export(str(file))


def read_notes(entry: Path) -> dict[str, Any] | None:
    """The notes of an assembled file, None when it was never written.

    Raises UsdFileError when the file has none that can be read: they hold choices made by people, and a build that
    went on without them would erase these choices.
    """
    if not entry.is_file():
        return None
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(entry), metadataOnly=True)
    except Tf.ErrorException as exc:
        raise UsdFileError(f"{entry} is not a readable USD file: {exc}") from exc
    flux = layer.customLayerData.get("flux") if layer else None
    if not flux:
        raise UsdFileError(f"{entry} was not written by FLUX, or has lost its notes")
    return dict(flux)

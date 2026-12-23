"""What the brick answers: the content of a file, what a cleaning removed, what a check found."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class UsdFileError(Exception):
    """A USD file that cannot be read or written."""


@dataclass(frozen=True)
class ExternalFile:
    """A file that the USD reads beside itself: another USD, a texture, a volume."""

    path: str
    """As written in the USD."""
    resolved: str
    is_absolute: bool
    exists: bool


@dataclass(frozen=True)
class FileSummary:
    """What a USD file holds, once the files it reads are composed."""

    path: str
    root_prims: list[str]
    default_prim: str
    kind: str
    """Kind of the default prim."""
    up_axis: str
    meters_per_unit: float
    fps: float
    has_written_fps: bool
    """False when the file gives no frame rate: USD then reads it at 24."""
    frame_range: tuple[float, float] | None
    """First and last time sample, None for a still file."""
    meshes: list[str]
    skeletons: list[str]
    materials: list[str]
    cameras: list[str]
    external_files: list[ExternalFile]


@dataclass(frozen=True)
class Removal:
    """Something that the department must not carry."""

    prim: str
    what: str
    """The type of the removed prim, or the property removed from a prim that stays."""


@dataclass(frozen=True)
class CleanReport:
    """What a cleaning changed between the native export and its result."""

    result: str
    removed: list[Removal] = field(default_factory=list[Removal])
    moved: dict[str, str] = field(default_factory=dict[str, str])
    """Each root prim of the export and its path in the result, when it changed."""


class Level(StrEnum):
    """How serious a finding is. Passing over a warning is the decision of the caller."""

    BLOCKING = "blocking"
    WARNING = "warning"


@dataclass(frozen=True)
class Finding:
    """One problem of a file."""

    level: Level
    code: str
    """Stable name of the problem, for a caller that translates or filters."""
    where: str
    """The prim or the file concerned."""
    message: str


@dataclass(frozen=True)
class BuildReport:
    """What an assembly wrote, and what the reader must know about it."""

    files: list[str]
    """Every file written, the one to open first. Empty when the build waits: nothing on disk changed."""
    findings: list[Finding]
    """Why the build waits (blocking), or what is worth a look (warning)."""

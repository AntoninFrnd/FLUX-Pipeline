"""How a shot is rendered with Karma: the settings, and the AOVs, which are the images rendered beside the beauty.

They are decided at several levels: the project, the sequence, the shot. A level only says what it changes, so that an
AOV added to the project also reaches a shot that has choices of its own.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from flux_usd.core.assembly_plan import check_prim_names

# The Hydra delegate of each engine.
ENGINES: Mapping[str, str] = MappingProxyType({"cpu": "BRAY_HdKarma", "xpu": "BRAY_HdKarmaXPU"})
# On each side: the image is then twice as wide and as high.
_MAX_OVERSCAN = 50


@dataclass(frozen=True)
class RenderSettings:
    """The settings of an image."""

    resolution: tuple[int, int] = (1920, 1080)
    samples: int = 128
    """Rays per pixel."""
    engine: str = "cpu"
    motion_blur: bool = True
    camera: str = ""
    """Its path in the shot, empty for the one that the shot assembles."""
    overscan: int = 0
    """The margin rendered on each side for the compositing, in percent of the image, which keeps its size."""

    def __post_init__(self) -> None:
        """Raise ValueError for a value that Karma would refuse, or ignore without a word."""
        size = self.resolution
        if not isinstance(size, tuple) or len(size) != 2 or not all(map(_is_positive, size)):
            raise ValueError(f"not a resolution: {size!r}")
        if not _is_positive(self.samples):
            raise ValueError(f"not a number of samples: {self.samples!r}")
        if self.engine not in ENGINES:
            raise ValueError(f"unknown engine {self.engine!r}, it is one of {', '.join(ENGINES)}")
        if not isinstance(self.motion_blur, bool):
            raise ValueError(f"motion blur is on or off, not {self.motion_blur!r}")
        if self.camera and not str(self.camera).startswith("/"):
            raise ValueError(f"not the path of a camera in the shot: {self.camera!r}")
        if self.overscan != 0 and not (_is_positive(self.overscan) and self.overscan <= _MAX_OVERSCAN):
            raise ValueError(f"the margin goes from 0 to {_MAX_OVERSCAN} percent, not {self.overscan!r}")


@dataclass(frozen=True)
class Aov:
    """One image of the render, written in the same file as the others."""

    source: str
    """What Karma reads: a light path, a value of the ray or a primvar, as `source_type` says."""
    source_type: str
    """`lpe`, `raw` or `primvar`."""
    data_type: str
    """USD type of a pixel: `color3f`."""
    pixel_format: str
    """How a pixel is stored: `color3h` for half precision, `float`."""
    channel: str = ""
    """Its name in the image, that of the AOV when empty."""
    pixel_filter: str = ""
    """How the rays of a pixel are mixed, in the words of Karma. Empty: averaged."""
    is_cryptomatte: bool = False

    def __post_init__(self) -> None:
        """Raise ValueError when Karma would render nothing for it."""
        if not self.source or self.source_type not in {"lpe", "raw", "primvar"}:
            raise ValueError(f"not a source of AOV: {self.source!r}, {self.source_type!r}")


# What a project renders before it changes anything: the beauty, what a denoiser and a compositing need, the mattes.
AOVS: Mapping[str, Aov] = MappingProxyType(
    {
        # Compositing programs show the channel C first.
        "beauty": Aov("C.*[LO]", "lpe", "color4f", "color4h", channel="C"),
        "albedo": Aov("CDA", "lpe", "color3f", "color3h"),
        "normal": Aov("ray:hitN", "raw", "normal3f", "half3", channel="N"),
        # The nearest value: an average of two depths is the depth of nothing.
        "depth": Aov("ray:hitPz", "raw", "float", "float", pixel_filter='["minmax",{"mode":"zmin"}]'),
        "cryptoObject": Aov("__name", "primvar", "float3", "float3", is_cryptomatte=True),
        "cryptoMaterial": Aov("__materialname", "primvar", "float3", "float3", is_cryptomatte=True),
    }
)


@dataclass(frozen=True)
class RenderChanges:
    """What one level changes to the levels before it."""

    settings: Mapping[str, Any] = field(default_factory=dict[str, Any])
    """New values, under the names of `RenderSettings`."""
    aovs: Mapping[str, Aov | None] = field(default_factory=dict[str, "Aov | None"])
    """The AOVs added or replaced, None for one turned off."""


@dataclass(frozen=True)
class RenderChoices:
    """What is rendered once every level has spoken."""

    settings: RenderSettings
    aovs: Mapping[str, Aov]


@dataclass(frozen=True)
class RenderPlan:
    """The render settings of a shot to write."""

    file_stem: str
    """Name of the file to write, without extension: the brick knows no naming rule."""
    shot: Path
    """The assembled shot: its camera is the one that renders."""
    output: str
    """The images, written as it is: `$JOB/shots/010/0020/render/v003/sh0020.$F4.exr`. husk starts a relative path from
    the folder where it is launched, not from the USD file."""
    levels: tuple[RenderChanges, ...] = ()
    """The changes of each level, the strongest last."""

    def __post_init__(self) -> None:
        """Raise ValueError when a level asks for something that does not exist."""
        merge_levels(self.levels)


def merge_levels(levels: Iterable[RenderChanges]) -> RenderChoices:
    """What the *levels* give together, the strongest last. Raises ValueError for a change that makes no sense."""
    settings = RenderSettings()
    aovs = dict(AOVS)
    for level in levels:
        try:
            settings = replace(settings, **level.settings)
        except TypeError as exc:
            raise ValueError(f"unknown render setting: {exc}") from exc
        for name, aov in level.aovs.items():
            if aov is None:
                aovs.pop(name, None)
            else:
                aovs[name] = aov

    check_prim_names(aovs)
    if not aovs:
        raise ValueError("every AOV is turned off: there is nothing to render")
    _check_channels(aovs)
    return RenderChoices(settings, aovs)


def read_render_changes(document: Mapping[str, Any]) -> RenderChanges:
    """The changes of a level written in a JSON *document*, `{"settings": {...}, "aovs": {...}}`.

    An AOV is `false` to turn it off, `true` to take back one of `AOVS`, or its description. Raises ValueError.
    """
    unknown = set(document) - {"settings", "aovs"}
    if unknown:
        raise ValueError(f"not render changes: {', '.join(sorted(unknown))}")

    settings = dict(document.get("settings", {}))
    if isinstance(settings.get("resolution"), list):
        # JSON has no tuple.
        settings["resolution"] = tuple(settings["resolution"])
    aovs: dict[str, Aov | None] = {}
    for name, value in document.get("aovs", {}).items():
        aovs[name] = _read_aov(name, value)
    return RenderChanges(settings, aovs)


def read_render_plan(document: Mapping[str, Any], folder: Path) -> RenderPlan:
    """The plan written in a JSON *document*, the relative path of its shot starting from *folder*.

    Raises ValueError when a key is missing or unknown.
    """
    try:
        values: dict[str, Any] = {
            "shot": folder / document["shot"],
            "levels": tuple(map(read_render_changes, document.get("levels", ()))),
        }
        return RenderPlan(**{**document, **values})
    except (KeyError, TypeError) as exc:
        raise ValueError(f"not a render plan: {exc}") from exc


def _read_aov(name: str, value: bool | Mapping[str, Any]) -> Aov | None:
    if value is False:
        return None
    if value is True:
        if name not in AOVS:
            raise ValueError(f"unknown AOV {name!r}: describe it, or take one of {', '.join(AOVS)}")
        return AOVS[name]
    try:
        return Aov(**value)
    except TypeError as exc:
        raise ValueError(f"not the description of an AOV, {name!r}: {exc}") from exc


def _check_channels(aovs: Mapping[str, Aov]) -> None:
    """Two AOVs with one name in the image would write over each other."""
    owners: dict[str, str] = {}
    for name, aov in aovs.items():
        channel = aov.channel or name
        if channel in owners:
            raise ValueError(f"{owners[channel]} and {name} have the same name in the image: {channel}")
        owners[channel] = name


def _is_positive(value: object) -> bool:
    # True is an int for Python, not a size for Karma.
    return isinstance(value, int) and not isinstance(value, bool) and value > 0

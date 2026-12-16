"""Texture rules of the .tx conform: which files conform, color or data role, and what a run reports.

A color map is sRGB-authored and converted to scene-linear; a data map (normal, roughness...) stays raw. A name
we cannot identify counts as data: a data map wrongly linearised is a silent render bug, a raw one is safe.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# Image extensions accepted as conform sources.
IMAGE_EXTENSIONS = frozenset({".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".hdr", ".bmp"})

# Filename tokens of a data map, kept raw.
DATA_TOKENS = (
    "normal", "nrm", "nml", "nor", "roughness", "rough", "rgh",
    "metallic", "metalness", "metal", "mtl", "specular", "spec",
    "displacement", "displace", "disp", "height", "ao", "occlusion",
    "opacity", "alpha", "mask", "bump", "gloss", "glossiness", "ior",
    "translucency", "cavity", "curvature", "scatter", "sss_amount",
    "emission_mask", "vector", "flow", "position", "pref", "utility",
)  # fmt: skip

# Filename tokens of a color map, converted to linear.
COLOR_TOKENS = (
    "basecolor", "base_color", "albedo", "diffuse", "diff", "color", "col",
    "emissive", "emission", "emit", "sss", "subsurface", "tint",
)  # fmt: skip

# Default colorspaces: literal names or OCIO roles, so the same code works with the ACES config or the built-ins.
DEFAULT_COLOR_IN = "srgb_texture"
DEFAULT_COLOR_OUT = "scene_linear"

# Placeholders of the UDIM tile number in an input pattern.
UDIM_PLACEHOLDERS = ("<UDIM>", "<udim>", "%(UDIM)d", "$UDIM")


def is_texture_source(path: Path) -> bool:
    """True for a conformable texture (by extension); a .tx never is."""
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def classify_role(path: Path) -> str:
    """'color' or 'data' from the file name; unknown names are 'data'."""
    stem = path.stem.lower()
    tokens = set(re.split(r"[^a-z0-9]+", stem))

    # Whole tokens first, so "color" does not match inside "colorless".
    if tokens & set(COLOR_TOKENS):
        return "color"
    if tokens & set(DATA_TOKENS):
        return "data"

    # Then inside concatenated names like "T_rock_BaseColor".
    if any(token in stem for token in COLOR_TOKENS):
        return "color"
    return "data"


def is_udim_pattern(text: str) -> bool:
    """True when *text* names a UDIM tile set."""
    return any(placeholder in text for placeholder in UDIM_PLACEHOLDERS)


def udim_regex(file_pattern: str) -> re.Pattern[str]:
    """Regex matching the tile files of a UDIM file name pattern ('rock_<UDIM>.exr')."""
    marked = file_pattern
    for placeholder in UDIM_PLACEHOLDERS:
        marked = marked.replace(placeholder, "@@UDIM@@")
    return re.compile("^" + re.escape(marked).replace("@@UDIM@@", r"\d{4}") + "$")


@dataclass
class ConformResult:
    """Outcome of conforming one source file."""

    src: Path
    dst: Path
    status: str  # "converted" | "skipped" | "failed"
    role: str = ""  # "color" | "data"
    colorspace: str = ""  # "srgb_texture->scene_linear" or "raw"
    bytes_in: int = 0
    bytes_out: int = 0
    error: str = ""


@dataclass
class ConformSummary:
    """A conform run: one result per source, the files left aside, the time it took."""

    results: list[ConformResult] = field(default_factory=list[ConformResult])
    ignored: list[Path] = field(default_factory=list[Path])
    seconds: float = 0.0

    @property
    def converted(self) -> int:
        """Number of sources converted."""
        return self._count("converted")

    @property
    def skipped(self) -> int:
        """Number of sources whose .tx was already up to date."""
        return self._count("skipped")

    @property
    def failed(self) -> int:
        """Number of sources that could not be converted."""
        return self._count("failed")

    @property
    def bytes_in(self) -> int:
        """Size of the converted sources."""
        return sum(result.bytes_in for result in self.results if result.status == "converted")

    @property
    def bytes_out(self) -> int:
        """Size of the .tx written."""
        return sum(result.bytes_out for result in self.results if result.status == "converted")

    def _count(self, status: str) -> int:
        return sum(1 for result in self.results if result.status == status)

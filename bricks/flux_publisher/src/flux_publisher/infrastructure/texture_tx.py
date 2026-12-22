"""Conform textures to mipped, tiled .tx files with OpenImageIO make_texture (open source, no licence token).

Pre-generating the .tx once at publish time stops Karma re-mipmapping full textures on every farm node. Python
only orchestrates: role, skip, UDIM tiles, parallel files. The source hash is stamped into the .tx header and read
back, so an unchanged source is skipped without a sidecar file to keep in sync.
"""

from __future__ import annotations

import concurrent.futures as futures
import hashlib
import importlib
import os
import re
import time
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Protocol

from flux_publisher.core.textures import (
    DEFAULT_COLOR_IN,
    DEFAULT_COLOR_OUT,
    IMAGE_EXTENSIONS,
    ConformResult,
    ConformSummary,
    classify_role,
    is_udim_pattern,
    udim_regex,
)

# make_texture strips custom attributes but keeps the standard TIFF fields: the provenance goes in
# ImageDescription (with the skip key) and Software.
TOOL_TAG = "flux-conform-t0"
DESCRIPTION_PREFIX = "flux-conform"
HASH_PATTERN = re.compile(r"src_sha1=([0-9a-f]{40})")
HASH_CHUNK_BYTES = 1 << 20
TILE_SIZE = 64

# One conform task as the process pool receives it: (source, out folder, color in, color out, force, colorconvert).
ConformTask = tuple[str, str | None, str, str, bool, bool]


class TextureSpec(Protocol):
    """The part of an OpenImageIO ImageSpec the conform sets."""

    tile_width: int
    tile_height: int

    def attribute(self, name: str, value: object, /) -> None:
        """Set one header or maketx attribute."""
        ...


class ColorConfig(Protocol):
    """The part of an OpenImageIO ColorConfig the conform reads."""

    def getColorSpaceNameByRole(self, role: str, /) -> str:  # noqa: N802  OpenImageIO's name
        """The colorspace an OCIO role maps to."""
        ...


def conform_set(
    inputs: Sequence[str],
    out_dir: Path | None = None,
    color_in: str = DEFAULT_COLOR_IN,
    color_out: str = DEFAULT_COLOR_OUT,
    force: bool = False,
    workers: int | None = None,
    colorconvert: bool = True,
) -> ConformSummary:
    """Conform files, folders and UDIM patterns, in parallel, and time the run."""
    files = _unique_sources(inputs)
    summary = ConformSummary(ignored=_ignored_in_folders(inputs, {str(file) for file in files}))
    if not files:
        return summary

    out_folder = str(out_dir) if out_dir else None
    tasks: list[ConformTask] = [(str(file), out_folder, color_in, color_out, force, colorconvert) for file in files]

    started = time.perf_counter()
    # One task, or one worker asked, runs inline: easier to debug and no process start.
    if workers == 1 or len(tasks) == 1:
        summary.results = [conform_task(task) for task in tasks]
    else:
        max_workers = workers or min(len(tasks), os.cpu_count() or 4)
        with futures.ProcessPoolExecutor(max_workers=max_workers) as pool:
            summary.results = list(pool.map(conform_task, tasks))
    summary.seconds = time.perf_counter() - started

    return summary


def conform_one(
    src: Path,
    out_dir: Path | None = None,
    color_in: str = DEFAULT_COLOR_IN,
    color_out: str = DEFAULT_COLOR_OUT,
    force: bool = False,
    colorconvert: bool = True,
) -> ConformResult:
    """Conform one image to a .tx beside it (or in *out_dir*); skipped when the .tx holds this source already."""
    src = Path(src)
    out_folder = Path(out_dir) if out_dir else src.parent
    dst = out_folder / f"{src.stem}.tx"
    role = classify_role(src)
    source_hash = file_sha1(src)

    if not force and stored_hash(dst) == source_hash:
        return ConformResult(
            src=src, dst=dst, status="skipped", role=role, bytes_in=src.stat().st_size, bytes_out=_size(dst)
        )

    out_folder.mkdir(parents=True, exist_ok=True)
    color_from, color_to = (None, None)
    if colorconvert:
        color_from, color_to = resolve_colorspaces(role, _is_integer_source(src), color_in, color_out)
    colorspace = f"{color_from}->{color_to}" if color_from and color_to else "raw"

    config = _texture_config(color_from, color_to)
    config.attribute("ImageDescription", f"{DESCRIPTION_PREFIX}; src_sha1={source_hash}; role={role}")

    oiio = openimageio()
    if not oiio.ImageBufAlgo.make_texture(oiio.MakeTextureMode.MakeTxTexture, str(src), str(dst), config):
        error = oiio.geterror() or "make_texture returned false"
        return ConformResult(src=src, dst=dst, status="failed", role=role, colorspace=colorspace, error=error)

    return ConformResult(
        src=src,
        dst=dst,
        status="converted",
        role=role,
        colorspace=colorspace,
        bytes_in=src.stat().st_size,
        bytes_out=_size(dst),
    )


def conform_task(task: ConformTask) -> ConformResult:
    """Process-pool entry point: top level, so it pickles on Windows spawn."""
    source, out_folder, color_in, color_out, force, colorconvert = task
    return conform_one(
        Path(source),
        Path(out_folder) if out_folder else None,
        color_in=color_in,
        color_out=color_out,
        force=force,
        colorconvert=colorconvert,
    )


def expand_inputs(pattern: str) -> list[Path]:
    """Source files of a UDIM pattern ('tex/rock_<UDIM>.exr'), a folder ('tex/') or one file."""
    path = Path(pattern)

    if is_udim_pattern(pattern):
        if not path.parent.exists():
            return []
        tile = udim_regex(path.name)
        tiles: list[Path] = []
        for file in path.parent.iterdir():
            if file.is_file() and tile.match(file.name):
                tiles.append(file)
        return sorted(tiles)

    if path.is_dir():
        images: list[Path] = []
        for file in path.iterdir():
            if file.is_file() and file.suffix.lower() in IMAGE_EXTENSIONS:
                images.append(file)
        return sorted(images)

    if path.is_file():
        return [path]
    return []


def openimageio() -> ModuleType:
    """The OpenImageIO module, imported on first use: an optional native dependency the backend loads without."""
    return importlib.import_module("OpenImageIO")


def file_sha1(path: Path) -> str:
    """Content hash of a source file: the skip key."""
    digest = hashlib.sha1()  # a change key, not a security hash
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(HASH_CHUNK_BYTES), b""):
            digest.update(block)
    return digest.hexdigest()


def stored_hash(tx_path: Path) -> str | None:
    """The source hash stamped into a .tx ImageDescription, None when absent."""
    if not tx_path.exists():
        return None

    image = openimageio().ImageInput.open(str(tx_path))
    if image is None:
        return None
    try:
        description = image.spec().getattribute("ImageDescription")
    finally:
        image.close()

    if not isinstance(description, str):
        return None
    match = HASH_PATTERN.search(description)
    return match.group(1) if match else None


def resolve_colorspaces(
    role: str, is_integer_source: bool, color_in: str, color_out: str
) -> tuple[str | None, str | None]:
    """(in, out) colorspaces for make_texture, or (None, None) to leave the pixels as they are.

    Only a color map in an integer (sRGB-authored) container converts, and only when both ends resolve in the
    active OIIO color config. Float containers (EXR, HDR) are authored linear already.
    """
    if role != "color" or not is_integer_source:
        return None, None

    config = openimageio().ColorConfig()
    names = set(config.getColorSpaceNames())
    color_from = resolve_space(config, names, color_in)
    color_to = resolve_space(config, names, color_out)
    if color_from and color_to:
        return color_from, color_to
    return None, None


def resolve_space(config: ColorConfig, names: set[str], requested: str) -> str | None:
    """A colorspace name, or the space an OCIO role ('scene_linear') maps to; None when neither is in *names*."""
    if requested in names:
        return requested
    try:
        resolved = config.getColorSpaceNameByRole(requested)
    except Exception:  # noqa: BLE001  an OIIO config without the role raises its own error types
        return None
    return resolved if resolved in names else None


def _texture_config(color_from: str | None, color_to: str | None) -> TextureSpec:
    """The make_texture settings, maketx-equivalent: 64x64 tiles, zip, lanczos3, NaN fixed."""
    config: TextureSpec = openimageio().ImageSpec()
    # Tiled output is what lets Karma stream tiles.
    config.tile_width = TILE_SIZE
    config.tile_height = TILE_SIZE
    config.attribute("compression", "zip")
    config.attribute("maketx:filtername", "lanczos3")
    config.attribute("maketx:fixnan", "box3")
    config.attribute("maketx:opaque_detect", 1)
    config.attribute("maketx:monochrome_detect", 0)
    config.attribute("maketx:constant_color_detect", 1)
    # The skip is ours (source hash), not make_texture's date check.
    config.attribute("maketx:updatemode", 0)
    if color_from and color_to:
        config.attribute("maketx:incolorspace", color_from)
        config.attribute("maketx:outcolorspace", color_to)
    config.attribute("Software", TOOL_TAG)
    return config


def _is_integer_source(src: Path) -> bool:
    """True when the source stores integer pixels (8-16 bit TIFF / PNG / JPG); unknown counts as float."""
    oiio = openimageio()
    image = oiio.ImageInput.open(str(src))
    if image is None:
        return False
    try:
        base_type = image.spec().format.basetype
    finally:
        image.close()

    kinds = oiio.BASETYPE
    integer_types = {kinds.UINT8, kinds.INT8, kinds.UINT16, kinds.INT16, kinds.UINT32, kinds.INT32}
    return base_type in integer_types


def _unique_sources(inputs: Sequence[str]) -> list[Path]:
    """Expanded source files of every input, each once, in order."""
    seen: dict[str, None] = {}
    for item in inputs:
        for file in expand_inputs(item):
            seen.setdefault(str(file), None)
    return [Path(name) for name in seen]


def _ignored_in_folders(inputs: Sequence[str], picked: set[str]) -> list[Path]:
    """Files of a folder input that were not conformed (a .psd...); a file or pattern input names its targets."""
    ignored: list[Path] = []
    for item in inputs:
        folder = Path(item)
        if folder.is_dir():
            for file in sorted(folder.iterdir()):
                if file.is_file() and str(file) not in picked:
                    ignored.append(file)
    return ignored


def _size(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0

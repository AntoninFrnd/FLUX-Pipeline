"""Name rules of a publish: the logical name a file is published under, and which version a published name is."""

from __future__ import annotations

from pathlib import Path

from flux_naming.naming import get_base_name, is_version_label, parse_version, split_extension

# Files written beside a LIVE that belong to it: its metadata and its link pointer.
LIVE_SIDE_SUFFIXES = (".flux.json", ".link")


def publish_filename(source: Path, target_name: str | None = None) -> str:
    """The logical FLUX name to publish *source* under.

    A source not named with FLUX tokens (a local `Capture.png`) only gives its bytes and its extension: the caller
    passes the composed token name as *target_name*. Without it, the source name itself must be a FLUX name.
    """
    if not target_name:
        return source.name

    if Path(target_name).suffix:
        return target_name
    return f"{target_name}{source.suffix}"


def file_extension(name: str) -> str:
    """Extension of *name* with its dot, compound ones kept whole ('a.bgeo.sc' -> '.bgeo.sc')."""
    _stem, extension = split_extension(name)
    return f".{extension}" if extension else ""


def is_version_folder(name: str) -> bool:
    """True for a 'vNNN' folder name."""
    return parse_version(name) is not None


def published_base_and_version(name: str, parent_name: str) -> tuple[str, str | None]:
    """(base, 'vNNN' | None) of a published file named *name* in the folder *parent_name*; None = the LIVE.

    live/<base>_live.ext[.link|.flux.json] -> (base, None); vNNN/<base>_vNNN.ext or a frame of a vNNN/ sequence
    -> (base, 'vNNN').
    """
    for suffix in LIVE_SIDE_SUFFIXES:
        name = name.removesuffix(suffix)

    stem, _extension = split_extension(name)
    # A frame of a sequence carries its number after a dot: x_v003.1001.exr.
    stem = stem.split(".", 1)[0]

    version: str | None = None
    last_slot = stem.rsplit("_", 1)[-1]
    if is_version_label(last_slot) and parse_version(last_slot):
        version = last_slot
    elif is_version_folder(parent_name):
        version = parent_name

    return get_base_name(stem), version

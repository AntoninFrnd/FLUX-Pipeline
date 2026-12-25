"""File operations the pipeline actions and the Flows nodes share: copy, move, list, write, zip, convert an image.

Plain functions on paths. None of them overwrites unless asked, and a refusal is a ValueError whose text is shown to
the artist (in French, as the rest of the interface).
"""

from __future__ import annotations

import importlib
import json
import shutil
from collections.abc import Callable
from pathlib import Path

from flux_runtime.files import move_whole


def make_dir(path: Path) -> Path:
    """Create *path* and its parents; nothing happens when it exists."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def copy_path(source: Path, destination: Path, overwrite: bool = False) -> Path:
    """Copy a file or a folder and return where it landed. Refuses to overwrite unless *overwrite*."""
    target = copy_target(source, destination)
    if target.exists() and not overwrite:
        raise ValueError(f"existe deja : {target}")

    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=overwrite)
    else:
        shutil.copy2(source, target)
    return target


def copy_target(source: Path, destination: Path) -> Path:
    """Where a copy lands: a file copied onto a folder keeps its name."""
    if destination.is_dir() and source.is_file():
        return destination / source.name
    return destination


def move_path(source: Path, destination: Path) -> Path:
    """Move (or rename) a file or a folder and return where it landed. Never overwrites."""
    target = move_target(source, destination)
    if target.exists():
        raise ValueError(f"existe deja : {target}")

    target.parent.mkdir(parents=True, exist_ok=True)
    move_whole(source, target)
    return target


def move_target(source: Path, destination: Path) -> Path:
    """Where a move lands: onto a folder = into it, with the same name."""
    if destination.is_dir():
        return destination / source.name
    return destination


def list_paths(
    folder: Path, recursive: bool = False, kind: str = "file", match: Callable[[str], bool] | None = None
) -> list[str]:
    """Sorted entries of *folder* whose name passes *match*; *kind*: file, dir or both."""
    found: list[str] = []
    entries = folder.rglob("*") if recursive else folder.glob("*")
    for entry in entries:
        wanted = (kind != "dir" and entry.is_file()) or (kind != "file" and entry.is_dir())
        if wanted and (match is None or match(entry.name)):
            found.append(str(entry))
    return sorted(found)


def write_json_atomic(path: Path, data: object) -> Path:
    """Write *data* as JSON next to *path* first, then swap it in; unlike json_files.write_json, a failure raises."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
    return path


def write_text_file(path: Path, text: object, append: bool = False) -> Path:
    """Write (or append to) a UTF-8 text file; an empty value writes an empty text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a" if append else "w", encoding="utf-8") as stream:
        stream.write(str(text or ""))
    return path


def zip_dir(folder: Path, destination: Path) -> str:
    """Zip *folder* into ``<destination>.zip`` and return the zip path."""
    return shutil.make_archive(str(destination), "zip", str(folder))


def convert_image_file(source: Path, destination: Path) -> Path:
    """Convert an image; the extension of *destination* picks the format."""
    # Optional native dependency: everything else here works without it.
    oiio = importlib.import_module("OpenImageIO")

    destination.parent.mkdir(parents=True, exist_ok=True)
    image = oiio.ImageBuf(str(source))
    if image.has_error or not image.write(str(destination)):
        raise ValueError(f"conversion impossible : {image.geterror() or source}")
    return destination

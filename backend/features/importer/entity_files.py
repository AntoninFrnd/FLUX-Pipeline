"""What an artist can import for one asset or one shot: the assembled USD, then every publish with its formats.

Read from the disk, so a file published by hand in the right folder is listed too.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

from core.publish_store import live_pointer, publish_layout
from flux_naming import layout
from flux_naming.constants import LIVE_LABEL, USD_DIR

if TYPE_CHECKING:
    from flux_naming.naming import FileTokens

# The frame number of a sequence: "smoke_v001.1001".
_FRAME = re.compile(r"\.\d+$")
_USD_EXTENSIONS = (".usd", ".usda", ".usdc", ".usdz")


@dataclass
class Product:
    """One thing to import, in every format and version it exists in."""

    step: str
    task: str
    variant: str
    element: str = ""
    """In a shot, the copy of the breakdown the file belongs to: "hero01"."""
    formats: dict[str, dict[str, str]] = field(default_factory=dict)
    """Extension -> version label -> path in the project, live first then the newest."""


@dataclass(frozen=True)
class EntityFiles:
    """Everything importable of an asset or a shot."""

    assembled: str
    """The assembled USD, in the project; "" when there is none yet."""
    products: list[Product]


def find_entity_files(project_path: Path, entity: Mapping[str, str], extensions: Collection[str]) -> EntityFiles:
    """The files of *entity* that a program reading *extensions* (with their dot) can import."""
    tokens = cast("FileTokens", entity)
    assembled = layout.usd_entry_file(project_path, tokens)
    readable = assembled.suffix in extensions and assembled.is_file()

    products: list[Product] = []
    for folder in _variant_folders(layout.entity_root(project_path, tokens)):
        products += _products_of(project_path, folder, extensions)
    return EntityFiles(layout.rel_posix(project_path, assembled) if readable else "", products)


def _variant_folders(entity_root: Path) -> Iterator[Path]:
    """The {step}/{task}/{variant} folders of an entity."""
    for folder in sorted(entity_root.glob("*/*/*")):
        if folder.is_dir() and folder.relative_to(entity_root).parts[0] != USD_DIR:
            yield folder


def _products_of(project_path: Path, folder: Path, extensions: Collection[str]) -> list[Product]:
    step, task, variant = folder.parts[-3:]
    versions = [(LIVE_LABEL, publish_layout.live_dir(folder))]
    for _number, version_folder in reversed(publish_layout.version_dirs(folder)):
        versions.append((version_folder.name, version_folder))

    products: dict[str, Product] = {}
    for version, version_folder in versions:
        for element, extension, file in _files_of(version_folder, version):
            if extension not in extensions:
                continue
            product = products.setdefault(element, Product(step, task, variant, element))
            # The first frame stands for its sequence.
            paths = product.formats.setdefault(_format_name(extension), {})
            paths.setdefault(version, layout.rel_posix(project_path, file))
    return list(products.values())


def _files_of(folder: Path, version: str) -> Iterator[tuple[str, str, Path]]:
    """(element, extension, file) of each published file of a version folder; a .link gives the file it names."""
    if not folder.is_dir():
        return
    for path in sorted(folder.iterdir()):
        stem, extension, role = live_pointer.parse_published_name(path.name)
        if role == "meta" or live_pointer.is_temp_name(path.name):
            continue
        file = live_pointer.link_target(path) if role == "link" else path
        if file is not None and file.is_dir():
            file = min(file.iterdir(), default=None)
        if file is None:
            continue

        _base, _version, element = _FRAME.sub("", stem).partition(f"_{version}")
        yield element.lstrip("_"), extension.lower(), file


def _format_name(extension: str) -> str:
    """One name for the four USD extensions: the artist picks "usd", not how it is stored."""
    return "usd" if extension in _USD_EXTENSIONS else extension.lstrip(".")

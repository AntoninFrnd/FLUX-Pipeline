"""Copy the images of assets and shots to a new folder, for a presentation or a client.

Each asset or shot gets its own folder with its thumbnail and the latest reference of every task:

    <chosen folder>/<project>_images/
        char_hero/
            thumbnail.webp
            modeling_geo.png
"""

from __future__ import annotations

import shutil
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from flux_naming.constants import LIVE_LABEL, REF_DIR

from flux_production.core.entity_paths import resolve_entity_rel
from flux_production.core.media import IMAGE_EXTS
from flux_production.core.ports import ResolveRel, TokenBook

THUMBNAILS_REL = "_production/thumbnails"


@dataclass(frozen=True)
class ImageOwner:
    """An asset (*type*, *name*) or a shot (*seq*, *name*) of the planning."""

    id: str
    kind: str
    name: str
    type: str = ""
    seq: str = ""


@dataclass(frozen=True)
class ExportedImages:
    folder: Path
    count: int


class ImageExport:
    """Reads the images of one pipe, over its tokens and its project-relative path routing."""

    def __init__(self, tokens: TokenBook, resolve_rel: ResolveRel) -> None:
        self._tokens = tokens
        self._resolve_rel = resolve_rel

    def export(self, project_path: Path, owners: Iterable[ImageOwner], dest_dir: Path) -> ExportedImages:
        """Copy the images of *owners* in a new folder of *dest_dir*; nothing is created when there is no image."""
        if not dest_dir.is_dir():
            raise FileNotFoundError(dest_dir)

        folder = _new_folder(dest_dir, f"{project_path.name}_images")
        count = 0
        for owner in owners:
            for name, source in self._images(project_path, owner):
                target = folder / f"{owner.type or owner.seq}_{owner.name}" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                count += 1
        return ExportedImages(folder, count)

    def _images(self, project_path: Path, owner: ImageOwner) -> Iterator[tuple[str, Path]]:
        """(file name in the export, source file) of every image of *owner*."""
        # The planning gives the id: it must stay one folder name, never a path.
        thumbnails = self._resolve_rel(project_path, f"{THUMBNAILS_REL}/{Path(owner.id).name}")
        for image in _live_images(thumbnails / REF_DIR):
            yield f"thumbnail{image.suffix}", image

        tokens = self._tokens.load(project_path)
        rel = resolve_entity_rel(project_path, tokens, owner.kind, owner.type, owner.name, owner.seq, owner.name)
        if rel is None:
            return

        root = project_path / rel
        for ref_dir in sorted(root.rglob(REF_DIR)):
            task = "_".join(ref_dir.parent.relative_to(root).parts) or "reference"
            for image in _live_images(ref_dir):
                yield f"{task}{image.suffix}", image


def _live_images(ref_dir: Path) -> list[Path]:
    files = sorted(ref_dir.glob(f"{LIVE_LABEL}.*"))
    return [path for path in files if path.suffix.lower() in IMAGE_EXTS]


def _new_folder(parent: Path, name: str) -> Path:
    """*name* in *parent*, numbered when it exists: an earlier export is never overwritten."""
    folder = parent / name
    number = 2
    while folder.exists():
        folder = parent / f"{name}_{number}"
        number += 1
    return folder

"""Rename a sequence / shot on disk, after the planning holds the new name (2026-09-27).

Renaming used to change production.json only: the folder kept its old name and the create-only sync made a
second, empty folder under the new name.

SAFETY CONTRACT
* Only an entity WITHOUT artist files is renamed. Publishes carry the name in their file names and in the USD
  paths they reference (last/ pointers, stages): renaming them would break every reference. Such an entity is
  refused with the files found (blockers).
* FLUX-generated content (``<shot>/usd/``: stages, logs) is regenerated under the new name; the old folder goes
  to ARCHIVE (never a delete). The empty step / task folders are recreated as they were.
* A sequence keeps its render scene (``shots/[ep/]<seq>/<seq>_render.hip`` + backups), renamed: the artist's
  lighting work is not regenerated. Its FLUX nodes still name the old sequence (reported).
* The planning side (new name + tombstone on the old one) is core.tombstones.rename_in_production.

Names are token values (ADR 0097): bare numbers, "010" / "0020".
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from flux_naming import layout
from flux_naming.constants import USD_DIR
from flux_naming.naming import format_token
from flux_naming.tokens import ep_of_seq
from flux_runtime.files import path_exists_safe

from flux_production.core.ports import ProjectFolders, TokenBook
from flux_production.core.tombstones import NUMBER_PATTERN
from flux_production.services.entity_archive import EntityArchive

GENERATED_DIR = USD_DIR
BACKUP_DIR = "backup"


class Renaming:
    """Disk side of a sequence / shot rename, over the pipe's tokens, folder manager and archive."""

    def __init__(self, tokens: TokenBook, folders: ProjectFolders, archive: EntityArchive) -> None:
        self._tokens = tokens
        self._folders = folders
        self._archive = archive

    def blockers(self, project_path: Path, kind: str, seq: str, shot: str = "") -> list[str]:
        """Artist files that forbid the rename (project-relative), empty when it is safe."""
        project_path = Path(project_path)
        seq, shot = format_token(seq), format_token(shot)
        main = self._archive.resolve_entity_rel(project_path, kind, seq=seq, shot=shot)
        if main is None:
            return []

        root = project_path / main
        generated = {root / GENERATED_DIR}
        if kind == "seq" and path_exists_safe(root):
            generated |= {folder / GENERATED_DIR for folder in root.iterdir() if folder.is_dir()}
            generated |= self._render_scene_paths(project_path, seq)

        files = _artist_files(root, generated)
        relative_paths: list[str] = []
        for path in files:
            relative_paths.append(str(path.relative_to(project_path)).replace("\\", "/"))
        return relative_paths

    def asset_blockers(self, project_path: Path, type_: str, name: str) -> list[str]:
        """Files of an asset that forbid its rename (project-relative), empty when it is safe."""
        project_path = Path(project_path)
        main = self._archive.resolve_entity_rel(project_path, "asset", type_=type_, name=name)
        if main is None:
            return []
        relative_paths: list[str] = []
        for path in _artist_files(project_path / main, set()):
            relative_paths.append(path.relative_to(project_path).as_posix())
        return relative_paths

    def archive_renamed_asset(self, project_path: Path, type_: str, name: str) -> str:
        """Archive the empty folder of the old name and drop its token; the archived path, "" without folder."""
        project_path = Path(project_path)
        main = self._archive.resolve_entity_rel(project_path, "asset", type_=type_, name=name)
        if main is None or not path_exists_safe(project_path / main):
            return ""
        archived = self._archive.archive_folder(project_path, main)
        self._archive.drop_tokens_under(project_path, main)
        return archived

    def rename_on_disk(self, project_path: Path, kind: str, seq: str, shot: str, new: str) -> dict[str, Any]:
        """Archive the old folder and rebuild it under the new name. Returns {"archived", "path", "warnings"}."""
        project_path = Path(project_path)
        seq, shot, new = format_token(seq), format_token(shot), format_token(new)
        if kind == "shot":
            return self._rename_shot(project_path, seq, shot, new)
        return self._rename_sequence(project_path, seq, new)

    def _rename_shot(self, project_path: Path, seq: str, shot: str, new: str) -> dict[str, Any]:
        main = self._archive.resolve_entity_rel(project_path, "shot", seq=seq, shot=shot)
        root = project_path / main if main else None
        folders = _folders_of(root, {root / GENERATED_DIR}) if root is not None else []

        archived = ""
        if main and root is not None and path_exists_safe(root):
            archived = self._archive.archive_folder(project_path, main)
            self._archive.drop_tokens_under(project_path, main)

        new_path = self._folders.create_shot(project_path, int(seq), int(new), seq_label=seq, shot_label=new)
        for folder in folders:
            (new_path / folder).mkdir(parents=True, exist_ok=True)
        return {"archived": archived, "path": str(new_path), "warnings": []}

    def _rename_sequence(self, project_path: Path, seq: str, new: str) -> dict[str, Any]:
        """Every shot is rebuilt under the new sequence; the render scene is kept, renamed."""
        warnings: list[str] = []
        episode = ep_of_seq(self._tokens.load(project_path), seq)
        main = self._archive.resolve_entity_rel(project_path, "seq", seq=seq)
        root = project_path / main if main else None

        shots: list[tuple[str, list[str]]] = []
        if root is not None and path_exists_safe(root):
            for folder in sorted(_number_folders(root)):
                shots.append((folder.name, _folders_of(folder, {folder / GENERATED_DIR})))

        found = self._folders.find_render_scene(project_path, seq)
        render_old = found.with_suffix("") if found else self._folders.render_scene_base(project_path, seq)
        kept = _scene_files(render_old)

        archived = ""
        if main and root is not None and path_exists_safe(root):
            archived = self._archive.archive_folder(project_path, main)
            self._archive.drop_tokens_under(project_path, main)

        self._tokens.add(project_path, "seq", new, episode)
        new_root = layout.seq_root(project_path, new, episode)
        new_root.mkdir(parents=True, exist_ok=True)

        # The render scene (lighting work) comes back from the archive under the new name.
        render_new = self._folders.render_scene_base(project_path, new)
        archived_lighting = None
        if archived and root is not None:
            archived_lighting = project_path / archived / render_old.parent.relative_to(root)
        _restore_render_scene(kept, archived_lighting, render_new.parent, seq, new)

        if not kept:
            self._folders.build_render_scene_later(project_path, new)
        else:
            warnings.append(
                f"scene de rendu gardee ({render_new.name}) : ses FLUX Shot Import / FLUX Sequence / "
                f"FLUX Render nomment encore {seq}, change la sequence dans leurs parametres"
            )

        for shot_name, folders in shots:
            new_path = self._folders.create_shot(
                project_path, int(new), int(shot_name), seq_label=new, shot_label=shot_name
            )
            for folder in folders:
                (new_path / folder).mkdir(parents=True, exist_ok=True)
            self._folders.ensure_shot_base(project_path, new, shot_name)

        return {"archived": archived, "path": str(new_root), "warnings": warnings}

    def _render_scene_paths(self, project_path: Path, seq: str) -> set[Path]:
        """The render scene files of *seq* and their backup folder (kept by a rename)."""
        base = self._folders.render_scene_base(project_path, seq)
        paths = {base.parent / BACKUP_DIR}
        if base.parent.exists():
            paths |= {path for path in base.parent.glob(base.name + ".*") if path.is_file()}
        return paths


def _scene_files(base: Path) -> list[Path]:
    """The files of the scene *base* (any extension, backups excluded)."""
    if not base.parent.exists():
        return []
    return [path for path in base.parent.glob(base.name + ".*") if path.is_file()]


def _restore_render_scene(kept: list[Path], archived_lighting: Path | None, target: Path, old: str, new: str) -> None:
    """Copy the kept scene files and their backups, from the archive when it moved, under the new name."""
    for path in kept:
        source = archived_lighting / path.name if archived_lighting else path
        if path_exists_safe(source):
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target / path.name.replace(old, new, 1))

    if archived_lighting is None or not path_exists_safe(archived_lighting / BACKUP_DIR):
        return
    for path in (archived_lighting / BACKUP_DIR).iterdir():
        if path.is_file():
            (target / BACKUP_DIR).mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / BACKUP_DIR / path.name.replace(old, new, 1))


def _artist_files(root: Path, generated: set[Path]) -> list[Path]:
    """Files under *root* that FLUX did not generate (outside the *generated* paths)."""
    if not path_exists_safe(root):
        return []
    files: list[Path] = []
    for path in root.rglob("*"):
        if path.is_file() and not _is_inside(path, generated):
            files.append(path)
    return files


def _folders_of(root: Path, skip: set[Path]) -> list[str]:
    """Relative folders under *root* (not inside *skip*), to recreate after the rename."""
    if not path_exists_safe(root):
        return []
    folders: list[str] = []
    for folder in root.rglob("*"):
        if folder.is_dir() and not _is_inside(folder, skip):
            folders.append(str(folder.relative_to(root)).replace("\\", "/"))
    return sorted(folders)


def _is_inside(path: Path, parents: set[Path]) -> bool:
    """True when *path* is one of *parents* or lies under one of them."""
    return path in parents or any(parent in parents for parent in path.parents)


def _number_folders(root: Path) -> list[Path]:
    """Sub-folders of *root* named like a shot number."""
    folders: list[Path] = []
    for path in root.iterdir():
        if path.is_dir() and NUMBER_PATTERN.match(path.name):
            folders.append(path)
    return folders

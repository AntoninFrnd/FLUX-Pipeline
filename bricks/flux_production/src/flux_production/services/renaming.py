"""Rename a sequence / shot on disk, after the planning holds the new name (2026-09-27).

Renaming used to change production.json only: the folder kept its old name and the create-only sync made a
second, empty folder under the new name.

SAFETY CONTRACT
* Only an entity WITHOUT artist files is renamed. Publishes carry the name in their file names and in the USD
  paths they reference (live/ pointers, stages): renaming them would break every reference. Such an entity is
  refused with the files found (blockers).
* FLUX-generated content (``<shot>/usd/``: stages, logs) is regenerated under the new name; the old folder goes
  to ARCHIVE (never a delete). The empty step / task folders are recreated as they were.
* The planning side (new name + tombstone on the old one) is core.tombstones.rename_in_production.

Names are token values (ADR 0097): bare numbers, "010" / "0020".
"""

from __future__ import annotations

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
        """Every shot is rebuilt under the new sequence."""
        episode = ep_of_seq(self._tokens.load(project_path), seq)
        main = self._archive.resolve_entity_rel(project_path, "seq", seq=seq)
        root = project_path / main if main else None

        shots: list[tuple[str, list[str]]] = []
        if root is not None and path_exists_safe(root):
            for folder in sorted(_number_folders(root)):
                shots.append((folder.name, _folders_of(folder, {folder / GENERATED_DIR})))

        archived = ""
        if main and root is not None and path_exists_safe(root):
            archived = self._archive.archive_folder(project_path, main)
            self._archive.drop_tokens_under(project_path, main)

        self._tokens.add(project_path, "seq", new, episode)
        new_root = layout.seq_root(project_path, new, episode)
        new_root.mkdir(parents=True, exist_ok=True)

        for shot_name, folders in shots:
            new_path = self._folders.create_shot(
                project_path, int(new), int(shot_name), seq_label=new, shot_label=shot_name
            )
            for folder in folders:
                (new_path / folder).mkdir(parents=True, exist_ok=True)

        return {"archived": archived, "path": str(new_root), "warnings": []}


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

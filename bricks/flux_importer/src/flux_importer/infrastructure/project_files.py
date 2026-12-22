"""Folders and files of a project on disk, read-only, and the stamp of a published file.

Projects may sit on OneDrive or a server share: listings are one level deep, never recursive.
"""

from __future__ import annotations

from pathlib import Path

from flux_runtime.logs import get_logger

log = get_logger(__name__)


def visible_subfolders(folder: Path) -> list[str]:
    """Names of the folders directly in *folder*, hidden ones (".x") left out, sorted; [] when unreadable."""
    try:
        names: list[str] = []
        for entry in folder.iterdir():
            if entry.is_dir() and not entry.name.startswith("."):
                names.append(entry.name)
        return sorted(names)
    except OSError as exc:
        log.warning("cannot list folders of %s: %s", folder, exc)
        return []


def files_in(folder: Path) -> list[Path]:
    """Files directly in *folder*, unsorted; [] when unreadable."""
    try:
        return [entry for entry in folder.iterdir() if entry.is_file()]
    except OSError as exc:
        log.warning("cannot list files of %s: %s", folder, exc)
        return []


def is_inside(child: Path, parent: Path) -> bool:
    """True when *child* is *parent* or lies under it."""
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def list_folders(project_path: Path, parent_rel: str = "") -> list[str]:
    """Folders directly under project_path/parent_rel, hidden ones left out; [] outside the project."""
    project_path = project_path.resolve()
    target = (project_path / parent_rel).resolve() if parent_rel else project_path

    if not is_inside(target, project_path):
        log.warning("list_folders: %s is outside project root", target)
        return []

    return visible_subfolders(target)


def list_files_immediate(folder_path: Path) -> list[Path]:
    """Files directly in *folder_path*, .json files left out, sorted by name without case."""
    files = files_in(folder_path.resolve())
    shown = [file for file in files if file.suffix.lower() != ".json"]
    return sorted(shown, key=lambda file: file.name.lower())


def source_stamp(path: str | Path) -> str:
    """State of a published file: changes when its LAST is rewritten ("" when missing)."""
    try:
        status = Path(path).stat()
    except OSError:
        return ""
    return f"{status.st_mtime_ns}:{status.st_size}"

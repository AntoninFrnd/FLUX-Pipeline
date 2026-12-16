"""PublishNotes: the note of a published file (N7), who published it, when and what changed.

Each publish adds one note per version to its folder's notes ({"name", "date", "time", "version", "modification",
"user"}). Clicking a published file (its LAST, a vNNN folder or a file inside it) shows the note of that version
and the history of its base, newest first.
"""

from __future__ import annotations

from pathlib import Path

from flux_naming.constants import LAST_LABEL

from flux_publisher.core.ports import PublishNote, PublishStore
from flux_publisher.core.publish_names import is_version_folder, published_base_and_version


class PublishNotes:
    """Reads the publish notes of *store*."""

    def __init__(self, store: PublishStore) -> None:
        self._store = store

    def publish_notes(self, project_path: str | Path, rel_path: str) -> dict[str, object]:
        """{"base", "version", "latest": note | None, "history": [notes newest first]} of a published file."""
        project = Path(project_path)
        target = project / str(rel_path).replace("\\", "/")
        base, version = base_and_version(target)
        history = self._notes_of(base, project, target if target.is_dir() else target.parent)

        latest: PublishNote | None = None
        if history and version:
            latest = next((note for note in history if note.get("version") == version), None)
        elif history:
            latest = history[0]

        return {"base": base, "version": version, "latest": latest, "history": history}

    def file_log(self, project_path: str | Path, rel_path: str) -> dict[str, object]:
        """The notes of *rel_path* and its folder's whole log.

        Broader than `publish_notes`: a file that is not a matching publish (a source beside the notes, a stale
        name) still gets its folder's notes, so the artist sees something in the Folder Manager.
        {"base", "version", "matched", "folder_log", "folder_path"}.
        """
        project = Path(project_path)
        target = project / str(rel_path).replace("\\", "/")
        base, version = base_and_version(target)
        own_folder = _notes_folder(target)
        return {
            "base": base,
            "version": version,
            "matched": self._notes_of(base, project, own_folder),
            "folder_log": self._store.read_notes(own_folder),
            "folder_path": str(own_folder),
        }

    def _notes_of(self, base: str, project: Path, start: Path) -> list[PublishNote]:
        """Notes of *base* in the first folder that has some, from *start* up, never above *project*."""
        # The notes live in the publish folder; a file can sit one or two folders below it.
        for folder in (start, start.parent, start.parent.parent):
            if project not in (folder, *folder.parents):
                break
            notes = [note for note in self._store.read_notes(folder) if _is_note_of(note, base)]
            if notes:
                return notes
        return []


def base_and_version(target: Path) -> tuple[str, str | None]:
    """(base, 'vNNN' | None) of a published file or version folder; None = the LAST (ADR 0097).

    A vNNN/ folder gives the base of its first file; any other folder gives no base.
    """
    if not target.is_dir():
        return published_base_and_version(target.name, target.parent.name)

    if not is_version_folder(target.name):
        return "", None
    for path in sorted(target.iterdir()):
        if path.is_file():
            return base_and_version(path)[0], target.name
    return "", target.name


def _notes_folder(target: Path) -> Path:
    """The publish folder holding the notes of a file or folder under it."""
    folder = target if target.is_dir() else target.parent
    if is_version_folder(folder.name) or folder.name == LAST_LABEL:
        return folder.parent
    return folder


def _is_note_of(note: PublishNote, base: str) -> bool:
    name = str(note.get("name", ""))
    return name == base or name.startswith(base + "_")

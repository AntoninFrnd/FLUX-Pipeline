"""Shape of the pipeline index: the on-disk snapshot of a project tree (ADR 0093).

<project>/<setup folder>/pipeline_index.json holds the folders, files and sizes seen by the last "Recharger", with its
date and author. It is written only on that explicit request.

RULE: the index is a possibly stale snapshot, for display and search only. It is NEVER used to decide a write (next
version number, LAST, publish, deletion): those always read the live filesystem. A reader that gets None must walk
the disk.
"""

from __future__ import annotations

from typing import TypedDict

INDEX_NAME = "pipeline_index.json"
VERSION = 1

# One file of the project: (project-relative posix path, size in bytes, modification time). A list in the JSON.
FileRow = tuple[str, int, float]


class IndexData(TypedDict):
    """One project's index."""

    version: int
    project: str
    scanned_at: float
    scanned_by: str
    dirs: list[str]
    files: list[FileRow]


def parse_index(data: object) -> IndexData | None:
    """The index read back from JSON, None when *data* is not the shape this version writes."""
    if not isinstance(data, dict):
        return None

    raw: dict[object, object] = data  # pyright: ignore[reportUnknownVariableType]
    fields = {str(key): value for key, value in raw.items()}
    scanned_at = fields.get("scanned_at")
    scanned_by = fields.get("scanned_by")
    if fields.get("version") != VERSION or not isinstance(scanned_at, int | float) or not isinstance(scanned_by, str):
        return None

    dirs = _string_list(fields.get("dirs"))
    files = _file_rows(fields.get("files"))
    if dirs is None or files is None:
        return None

    project = fields.get("project")
    return {
        "version": VERSION,
        "project": project if isinstance(project, str) else "",
        "scanned_at": float(scanned_at),
        "scanned_by": scanned_by,
        "dirs": dirs,
        "files": files,
    }


def _string_list(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None

    items: list[object] = list(value)  # pyright: ignore[reportUnknownArgumentType]
    strings = [item for item in items if isinstance(item, str)]
    return strings if len(strings) == len(items) else None


def _file_rows(value: object) -> list[FileRow] | None:
    """Each row is [relative path, size in bytes, modification time]; one bad row makes the whole index unreadable."""
    if not isinstance(value, list):
        return None

    rows: list[FileRow] = []
    for row in value:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(row, list) or len(row) != 3:  # pyright: ignore[reportUnknownArgumentType]
            return None

        path, size, modified = row  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(path, str) or not isinstance(size, int) or not isinstance(modified, int | float):
            return None

        rows.append((path, size, float(modified)))

    return rows

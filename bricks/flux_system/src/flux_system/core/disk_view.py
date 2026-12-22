"""The disk page payload: heaviest files and per-project totals, from the indexes of the projects in scope."""

from __future__ import annotations

import heapq
from pathlib import Path
from typing import Any

from flux_system.core.pipeline_index import IndexData


def build_view(
    projects_dir: Path,
    project: str | None,
    limit: int,
    indexes: dict[str, IndexData | None],
) -> dict[str, Any]:
    """Disk page payload from {project name: index, or None when the project was never indexed}."""
    present = {name: index for name, index in indexes.items() if index is not None}

    files: list[tuple[int, str, str, float]] = []
    for name, index in present.items():
        for relative, size, modified in index["files"]:
            files.append((size, f"{name}/{relative}", name, modified))
    heaviest = heapq.nlargest(limit, files, key=lambda row: row[0])

    # (project, total size, file count), heaviest project first.
    totals: list[tuple[str, int, int]] = []
    for name, index in present.items():
        totals.append((name, sum(size for _, size, _ in index["files"]), len(index["files"])))
    totals.sort(key=lambda row: row[1], reverse=True)
    by_project = [{"project": name, "size": size, "file_count": count} for name, size, count in totals]

    # Several projects: show the oldest scan, the one that limits how fresh the page is.
    oldest = min(present.values(), key=lambda index: index["scanned_at"], default=None)

    return {
        "root": str(projects_dir / project if project else projects_dir),
        "total_bytes": sum(size for _, size, _ in totals),
        "file_count": sum(count for _, _, count in totals),
        "top_files": [
            {"rel": relative, "project": name, "size": size, "mtime": modified}
            for (size, relative, name, modified) in heaviest
        ],
        "by_project": [] if project else by_project,
        "scanned_at": oldest["scanned_at"] if oldest else None,
        "scanned_by": oldest["scanned_by"] if oldest else "",
        "not_indexed": [name for name, index in indexes.items() if index is None],
        "errors": [],
    }

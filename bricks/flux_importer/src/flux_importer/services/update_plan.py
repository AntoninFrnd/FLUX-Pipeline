"""The status of every FLUX import tagged in a scene: which ones follow a newer publish."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from flux_importer.core.tracking import import_status
from flux_importer.infrastructure.project_files import source_stamp

TAG_KEYS = ("node", "project", "source", "mode")


def plan_updates(items: Sequence[Mapping[str, object]], project_paths: Mapping[str, Path]) -> list[dict[str, object]]:
    """Status of every tagged import: {"node", "project", "source", "mode", "status", "stamp"}.

    status: "update" (the published file changed), "current", "frozen" (vNNN import), "missing" (published file
    or project gone). *project_paths* maps a project name to its folder.
    """
    plan: list[dict[str, object]] = []
    for item in items:
        rel = str(item.get("source") or "")
        project = project_paths.get(str(item.get("project") or ""))
        stamp = source_stamp(project / rel) if project is not None and rel else ""

        entry: dict[str, object] = {key: item.get(key, "") for key in TAG_KEYS}
        entry["status"] = import_status(rel, stamp, str(item.get("stamp") or ""))
        entry["stamp"] = stamp
        plan.append(entry)

    return plan

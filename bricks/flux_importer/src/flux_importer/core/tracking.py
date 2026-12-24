"""Which DCC imports are behind their published file (X4, ADR 0017).

A FLUX import in a scene carries a tag: project, the project-relative published file, its stamp at import time
and the mode. An import of a LIVE file follows new publishes; an import of a vNNN file is frozen on purpose.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

STATUSES = ("update", "current", "frozen", "missing")

# A version folder or a file named after a version: ..._v012/... or ..._v003.abc
_FROZEN_PATTERN = re.compile(r"(^|[_/\\])v\d{3,}([_./\\]|$)")


def is_frozen(rel: str) -> bool:
    """True for a file inside a version folder or named after a version (vNNN)."""
    return bool(_FROZEN_PATTERN.search(str(rel).replace("\\", "/")))


def import_status(rel: str, stamp: str, tagged_stamp: str) -> str:
    """Status of one tagged import, from the published file's stamp now and at import time.

    "missing" (published file or project gone), "frozen" (vNNN import), "update" (the published file changed),
    "current".
    """
    if not stamp:
        return "missing"
    if is_frozen(rel):
        return "frozen"
    if stamp != tagged_stamp:
        return "update"
    return "current"


def summary(plan: Sequence[Mapping[str, object]], done: int, failed: Sequence[str]) -> str:
    """One line for the DCC view message (no em dash, the maintainer)."""
    if not plan:
        return "Aucun import FLUX dans la scene"

    counts = {status: sum(1 for item in plan if item["status"] == status) for status in STATUSES}
    parts = [f"{done} mis a jour" if done else "rien a mettre a jour"]
    if counts["current"]:
        parts.append(f"{counts['current']} deja a jour")
    if counts["frozen"]:
        parts.append(f"{counts['frozen']} figes (vNNN)")
    if counts["missing"]:
        parts.append(f"{counts['missing']} introuvables")
    if failed:
        parts.append(f"{len(failed)} en echec : " + ", ".join(failed[:3]))

    return "Imports FLUX : " + ", ".join(parts)

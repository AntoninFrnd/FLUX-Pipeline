# validator.py — the finding every USD check reports.

from __future__ import annotations

from dataclasses import dataclass

ERROR = "error"
WARN = "warn"


@dataclass(frozen=True)
class Issue:
    """One validation finding. *level* is ``error`` or ``warn``; *prim* is the
    offending path when relevant."""

    level: str
    msg: str
    prim: str | None = None

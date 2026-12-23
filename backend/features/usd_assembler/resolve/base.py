# base.py — what a resolution returns or raises. Pure python (no pxr).

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ResolvedAsset:
    """A pipeline identity frozen to a concrete published USD file.

    *path* is the resolved layer file, *default_prim* its root prim name (target
    of references/payloads), *version* the concrete version label (never
    "latest" — resolution freezes it for determinism).
    """

    path: Path
    default_prim: str
    version: str


class ResolveError(RuntimeError):
    """Raised when an asset identity cannot be resolved to a published file."""

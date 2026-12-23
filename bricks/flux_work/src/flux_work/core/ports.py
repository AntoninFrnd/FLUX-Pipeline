"""What the FLUX Work engine asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in the pipeline index of a project (flux_system) and the Production Timeline lookups
(flux_production). The brick's own command line plugs in no index (the cleaner walks the project) and needs no
Timeline (the render sync only runs inside FLUX).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

# A JSON object: a version manifest, a lock, a Production sequence or shot.
Document = dict[str, object]

# The folders of a project listed by its pipeline index (relative, "/" separated), None when there is no usable
# index (missing, unreadable): the caller then walks the disk.
IndexedDirs = Callable[[Path], list[str] | None]


class Timeline(Protocol):
    """The Production Timeline lookups the render sync needs (sequences and shots of production.json)."""

    def find_sequence(self, production: Document, name: str, /) -> Document | None:
        """The sequence *name*, or None."""
        ...

    def find_shot(self, production: Document, seq_id: str, name: str, /) -> Document | None:
        """The shot *name* of the sequence *seq_id*, or None."""
        ...

    def add_shot(self, production: Document, seq_id: str, name: str, /, origin: str = ...) -> Document:
        """Append the shot *name* to the sequence *seq_id* and return it."""
        ...

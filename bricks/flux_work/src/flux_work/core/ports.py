"""What the FLUX Work engine asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in the pipeline index of a project (flux_system). The brick's own command line plugs in no
index (the cleaner walks the project).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

# A JSON object: a version manifest, a lock.
Document = dict[str, object]

# The folders of a project listed by its pipeline index (relative, "/" separated), None when there is no usable
# index (missing, unreadable): the caller then walks the disk.
IndexedDirs = Callable[[Path], list[str] | None]

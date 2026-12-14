"""What the review player asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in the Keyframe exe chosen in its user settings; the brick's own command line runs with
detection alone.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

# The Keyframe exe chosen by hand in the pipe's settings, or None.
ConfiguredExe = Callable[[], str | None]

# Starts *exe* detached on *file*; raises OSError when it cannot.
StartPlayer = Callable[[Path, str], None]


def no_configured_exe() -> str | None:
    """A pipe where nobody chose the Keyframe exe: detection alone."""
    return None

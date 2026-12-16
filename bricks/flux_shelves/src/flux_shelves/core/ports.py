"""What the shelves ask of the pipe they run in (ADR 0096, engine + ports).

The FLUX backend plugs in its per-machine config, the live Houdini sessions, the HDA builders of its Houdini driver
and the installs owned by other DCC drivers (Unreal host project, ZBrush bridge, Maya autostart). The brick's own
command line plugs in one prefs file and no live DCC: shelf files and staged HDAs only.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

# The reply of a Houdini session to a script: {"ok": bool, "result": ..., "error": str}.
HoudiniReply = dict[str, object]

# Build one FLUX HDA: (builder module, builder function, output .hda path) -> {"ok": bool, "error": str}.
BuildHda = Callable[[str, str, str], dict[str, object]]


class Prefs(Protocol):
    """Prefs of this workstation (the Maya tool selection lives there)."""

    def get(self, key: str) -> object:
        """The value stored under *key*, None when there is none."""
        ...

    def set(self, key: str, value: object) -> None:
        """Store *value* under *key*."""
        ...


class Houdini(Protocol):
    """The Houdini sessions open on this machine."""

    def is_connected(self) -> bool:
        """True when the main Houdini session answers."""
        ...

    def run(self, code: str, timeout: float) -> HoudiniReply:
        """Run *code* in the main session; its `result` variable comes back in the reply."""
        ...

    def open_ports(self) -> list[int]:
        """The ports of every connected Houdini session."""
        ...

    def run_on(self, port: int, code: str, timeout: float) -> HoudiniReply:
        """Run *code* in the session listening on *port*."""
        ...


class Bridges(Protocol):
    """DCC installs the brick does not own, driven by the pipe's DCC drivers."""

    def unreal_editors(self) -> dict[str, str]:
        """{"5.6": UnrealEditor.exe} of every Unreal found on this machine."""
        ...

    def unreal_project_engine(self) -> str | None:
        """Engine version of the installed FLUX host project, None when it is not installed."""
        ...

    def install_unreal(self, exe: str) -> tuple[bool, str]:
        """Install the FLUX host project and its plugin for the Unreal of *exe*."""
        ...

    def remove_unreal(self) -> tuple[bool, str]:
        """Remove the FLUX host project and its plugin."""
        ...

    def zbrush_data_dirs(self) -> list[Path]:
        """The ZBrush data folders of this machine, one per installed version."""
        ...

    def install_zbrush_bridge(self) -> tuple[bool, str]:
        """Install the FLUX bridge plugin of ZBrush (its FLUX menu)."""
        ...

    def refresh_maya_autostart(self) -> dict[str, object] | None:
        """Rewrite a stale FLUX block of Maya's userSetup.py; None when the autostart is not installed."""
        ...

"""What the system housekeeping asks of the pipe it runs in (ADR 0096, engine + ports).

The FLUX backend plugs in the projects folder, the manual folders of the workspace, the DCC drivers, the shelf
installer and the DCC exe paths of the user settings. The brick's own command line plugs in plain folders and has no
DCC drivers: the uninstall cleanup only runs inside FLUX.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

# The folder holding one sub-folder per project.
ProjectsDir = Callable[[], Path]
# True when a project may be shown to the active user.
IsShown = Callable[[str], bool]
# A folder of the workspace, None while the pipe has no root yet (first launch).
OptionalDir = Callable[[], Path | None]
# The exe path the user set for a DCC key, None when there is none.
ExePathOf = Callable[[str], str | None]


class DccDriver(Protocol):
    """The autostart side of one DCC: what FLUX wrote into it and how to take it out."""

    def is_installed(self, exe: str | None) -> bool:
        """True when FLUX's bridge or autostart is installed in the DCC."""
        ...

    def get_startup_file(self, exe: str | None) -> object:
        """The startup file holding the FLUX block, None when the DCC has none."""
        ...

    def uninstall(self, exe: str | None) -> object:
        """Remove the FLUX block and files from the DCC."""
        ...


class HoudiniDriver(Protocol):
    """Houdini keeps one preferences folder per version, so it is swept folder by folder."""

    def all_user_prefs_dirs(self) -> list[Path]:
        """Every houdini<version> preferences folder of the user."""
        ...

    def find_traces(self, prefs: Path) -> list[Path]:
        """What FLUX wrote under one preferences folder."""
        ...

    def purge_prefs_dir(self, prefs: Path) -> list[str]:
        """Remove what FLUX wrote under one preferences folder, return what changed."""
        ...


class DccTools(Protocol):
    """The DCC side of the uninstall: drivers and the folders FLUX filled."""

    def autostart(self, dcc_key: str) -> DccDriver:
        """The driver of one DCC key (maya, nuke, zbrush...)."""
        ...

    def houdini(self) -> HoudiniDriver:
        """The Houdini driver."""
        ...

    def startup_files(self, dcc_key: str) -> list[Path]:
        """Shared startup scripts of a DCC that may hold a FLUX block."""
        ...

    def painter_installed_presets(self) -> list[Path]:
        """The FLUX export presets installed in Substance Painter."""
        ...

    def painter_remove_presets(self) -> list[str]:
        """Remove the FLUX presets the artist did not edit, return what went."""
        ...

    def marvelous_pylib_dir(self) -> Path:
        """The folder of the helper libraries FLUX downloaded for Marvelous Designer."""
        ...

    def documents_dir(self) -> Path:
        """The user's real Documents folder."""
        ...


class ShelfTools(Protocol):
    """The shelves and UI FLUX installs in Maya and ZBrush."""

    def installed_dcc_versions(self, dcc: str) -> list[str]:
        """Installed versions of a DCC."""
        ...

    def find_flux_maya_traces(self, version: str) -> list[Path]:
        """What FLUX wrote in one Maya version."""
        ...

    def remove_flux_maya_traces(self, version: str) -> list[str]:
        """Remove what FLUX wrote in one Maya version."""
        ...

    def zbrush_versions(self) -> list[str]:
        """Installed ZBrush versions."""
        ...

    def zbrush_ui_is_installed(self, version: str) -> bool:
        """True when the FLUX interface is installed in this ZBrush."""
        ...

    def remove_zbrush_ui(self, version: str) -> tuple[bool, str]:
        """Remove the FLUX interface from one ZBrush, return (done, message)."""
        ...

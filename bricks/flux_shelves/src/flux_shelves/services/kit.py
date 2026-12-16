"""ShelfKit: every service of the brick wired on one set of ports, so the backend door and the CLI build it alike."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flux_shelves.core.hda_builds import HOUDINI_SHELF_FILE
from flux_shelves.core.ports import Bridges, BuildHda, Houdini, Prefs
from flux_shelves.infrastructure.user_dirs import UserDirs
from flux_shelves.services.houdini_hdas import HoudiniHdas
from flux_shelves.services.houdini_shelf import HoudiniShelf
from flux_shelves.services.maya_shelf import MayaShelf
from flux_shelves.services.shelves import Shelves
from flux_shelves.services.stale_files import StaleFiles
from flux_shelves.services.zbrush_ui import ZBrushUi

ZBRUSH_UI_FILE = "flux_ui_zbrush.cfg"


@dataclass(frozen=True)
class ShelfKit:
    """The services of the brick, sharing their ports."""

    shelves: Shelves
    maya: MayaShelf
    hdas: HoudiniHdas
    zbrush: ZBrushUi

    def stale_files(self, version: str) -> StaleFiles:
        """The old FLUX files service, for one DCC *version*."""
        return StaleFiles(
            hdas=self.hdas, maya_shelf_dir=self.shelves.dirs.maya_shelf_dir(version), houdini=self.hdas.houdini
        )


def assemble(
    *,
    prefs: Prefs,
    houdini: Houdini,
    build_hda: BuildHda,
    bridges: Bridges,
    dirs: UserDirs,
    resources: Path,
    staging: Path,
) -> ShelfKit:
    """Wire every service on the given ports; *resources* is the shelves folder (maya/, houdini/, zbrush/)."""
    maya = MayaShelf(prefs=prefs, dirs=dirs, sources=resources / "maya")
    hdas = HoudiniHdas(houdini=houdini, build_hda=build_hda, dirs=dirs, staging=staging)
    houdini_shelf = HoudiniShelf(
        houdini=houdini, hdas=hdas, dirs=dirs, source=resources / "houdini" / HOUDINI_SHELF_FILE
    )
    zbrush = ZBrushUi(
        data_dirs=bridges.zbrush_data_dirs,
        source=resources / "zbrush" / ZBRUSH_UI_FILE,
        install_bridge=bridges.install_zbrush_bridge,
    )
    shelves = Shelves(dirs=dirs, maya=maya, houdini=houdini_shelf, zbrush=zbrush, bridges=bridges)
    return ShelfKit(shelves=shelves, maya=maya, hdas=hdas, zbrush=zbrush)

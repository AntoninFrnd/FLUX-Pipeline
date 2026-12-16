"""flux_shelves: the FLUX shelves, HDAs and UI files of the DCCs of one machine (Maya, Houdini, ZBrush, Unreal).

Public names are re-exported here; the layers below are the brick's own business.
"""

from flux_shelves.core.hda_builds import HDA_BUILDS, HdaBuild, hda_filenames
from flux_shelves.core.maya_tools import MAYA_TOOLS, MayaTool
from flux_shelves.core.ports import Bridges, BuildHda, Houdini, HoudiniReply, Prefs
from flux_shelves.infrastructure.hda_files import purge_hda_backups
from flux_shelves.infrastructure.user_dirs import UserDirs, staging_dir
from flux_shelves.services.kit import ShelfKit, assemble
from flux_shelves.services.shelves import SUPPORTED_DCCS

__all__ = [
    "HDA_BUILDS",
    "MAYA_TOOLS",
    "SUPPORTED_DCCS",
    "Bridges",
    "BuildHda",
    "HdaBuild",
    "Houdini",
    "HoudiniReply",
    "MayaTool",
    "Prefs",
    "ShelfKit",
    "UserDirs",
    "assemble",
    "hda_filenames",
    "purge_hda_backups",
    "staging_dir",
]

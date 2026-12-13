"""Public door of shelf_manager: the only module other code imports from features.shelf_manager.

Shelf manager installs FLUX's shelves, HDAs and UI files into the DCCs found on the machine
(Maya, Houdini, ZBrush) and removes them; the app reconciles them at launch and the uninstall
cleanup removes every trace.
"""

from __future__ import annotations

from features.shelf_manager.shelf_core import (
    ensure_hdas_in_session,
    find_flux_maya_traces,
    install_hdas,
    reconcile_installed_dccs,
    remove_flux_maya_traces,
    remove_hdas,
)
from features.shelf_manager.shelf_core import get_installed_versions as installed_dcc_versions
from features.shelf_manager.zbrush_ui import get_versions as zbrush_versions
from features.shelf_manager.zbrush_ui import is_installed as zbrush_ui_is_installed
from features.shelf_manager.zbrush_ui import remove as remove_zbrush_ui

__all__ = [
    "ensure_hdas_in_session",
    "find_flux_maya_traces",
    "install_hdas",
    "installed_dcc_versions",
    "reconcile_installed_dccs",
    "remove_flux_maya_traces",
    "remove_hdas",
    "remove_zbrush_ui",
    "zbrush_ui_is_installed",
    "zbrush_versions",
]

"""Public door of launcher: the only module other code imports from features.launcher.

The launcher finds the DCCs installed on the machine and starts them detached from FLUX, with an
environment cleaned of FLUX's own Python. resolve_exe and clean_environment wrap two private
helpers that the headless bridges also need, so they keep one implementation.
"""

from __future__ import annotations

from features.launcher import launcher_core
from features.launcher.bridges import install_all_bridges
from features.launcher.launcher_core import (
    DCC_FRONTEND_KEYS,
    find_dcc_exe,
    get_installed_dccs,
    launch_dcc,
    launch_exe,
    list_dcc_candidates,
    set_custom_exe_path,
)

__all__ = [
    "DCC_FRONTEND_KEYS",
    "clean_environment",
    "find_dcc_exe",
    "get_installed_dccs",
    "install_all_bridges",
    "launch_dcc",
    "launch_exe",
    "list_dcc_candidates",
    "resolve_exe",
    "set_custom_exe_path",
]


def resolve_exe(dcc_name: str) -> str | None:
    """The executable of *dcc_name*: the path the user set first, then the one detected, else None."""
    return launcher_core._resolve_exe(dcc_name)  # pyright: ignore[reportPrivateUsage]


def clean_environment() -> dict[str, str]:
    """A copy of the environment without FLUX's Python, so a child process starts like a Start-menu launch."""
    return launcher_core._child_env()  # pyright: ignore[reportPrivateUsage]

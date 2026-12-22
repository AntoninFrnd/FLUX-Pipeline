"""Public door of shelf_manager: the only module other code imports from features.shelf_manager.

The engine is the flux_shelves brick (bricks/flux_shelves): the FLUX shelves, HDAs and UI files of the DCCs found on
this machine (Maya, Houdini, ZBrush, Unreal), their refresh at launch, the traces removed by the uninstaller and the
old FLUX files left after a reinstall. This door plugs into it what only the FLUX backend knows: the per-machine
config (the Maya tool selection), the live Houdini sessions (dcc.api, core.dcc_instances), the HDA builders of the
Houdini driver, the Unreal / ZBrush / Maya drivers, the launcher's Unreal list and backend/resources/shelves.

The services are built at each call, so a test that patches core.config, the environment or a DCC driver is
followed. The function names are the ones callers used before the brick existed.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, cast

from core import config
from dcc import api as dcc_api
from flux_shelves import HDA_BUILDS, HoudiniReply, ShelfKit, UserDirs, assemble, staging_dir

__all__ = [
    "HDA_BUILDS",
    "HDA_STAGING_DIR",
    "build_flux_shelf_mel",
    "ensure_hdas_in_session",
    "find_flux_maya_traces",
    "get_installed_versions",
    "get_shelf_tool_selection",
    "install_flux_shelf",
    "install_hdas",
    "install_shelf",
    "installed_dcc_versions",
    "is_hda_installed",
    "is_shelf_installed",
    "list_tools",
    "reconcile_installed_dccs",
    "remove_flux_maya_traces",
    "remove_hdas",
    "remove_shelf",
    "remove_stale_files",
    "remove_zbrush_ui",
    "set_shelf_tool_selection",
    "stale_files",
    "zbrush_ui_is_installed",
    "zbrush_versions",
]

# The shelf, tool and UI files FLUX ships (maya/, houdini/, zbrush/).
RESOURCES = Path(__file__).resolve().parents[2] / "resources" / "shelves"
# Copy of the last live-built HDAs, used by an install while Houdini is closed.
HDA_STAGING_DIR = staging_dir(os.environ)


# ── Shelves of every DCC ──────────────────────────────────────────────────────


def get_installed_versions(dcc_name: str) -> list[str]:
    """The versions of *dcc_name* (Maya, Houdini, ZBrush, Unreal) found on this machine."""
    return _kit().shelves.versions(dcc_name)


installed_dcc_versions = get_installed_versions


def is_shelf_installed(dcc_name: str, version: str) -> bool:
    """True when the FLUX shelf of *dcc_name* *version* is installed."""
    return _kit().shelves.is_installed(dcc_name, version)


def install_shelf(dcc_name: str, version: str) -> tuple[bool, str]:
    """Install the FLUX shelf of *dcc_name* *version* (Houdini: with its HDAs). Returns (success, message)."""
    return _kit().shelves.install(dcc_name, version)


def remove_shelf(dcc_name: str, version: str) -> tuple[bool, str]:
    """Remove the FLUX shelf of *dcc_name* *version* (Houdini keeps its HDAs). Returns (success, message)."""
    return _kit().shelves.remove(dcc_name, version)


def reconcile_installed_dccs() -> dict[str, list[dict[str, object]]]:
    """At launch: rewrite the Maya shelves and autostart that drifted; never installs anywhere new."""
    return _kit().shelves.reconcile()


# ── Maya tools → single Flux shelf ────────────────────────────────────────────


def list_tools() -> list[dict[str, str]]:
    """The Maya tool catalogue (id, label, filename)."""
    return _kit().maya.tools()


def get_shelf_tool_selection() -> list[str]:
    """The ticked Maya tools (every tool when nothing was saved)."""
    return _kit().maya.selection()


def set_shelf_tool_selection(ids: Sequence[str]) -> None:
    """Save the ticked Maya tools."""
    _kit().maya.save_selection(ids)


def build_flux_shelf_mel(selected_ids: Sequence[str]) -> str:
    """shelf_Flux.mel with the buttons of the tools *selected_ids* and the pipeline buttons."""
    return _kit().maya.build_mel(selected_ids)


def install_flux_shelf(version: str, selected_ids: Sequence[str] | None = None) -> tuple[bool, str]:
    """Write the FLUX shelf of Maya *version* with the tools *selected_ids* (or the saved ones), and save them."""
    return _kit().maya.install(version, selected_ids)


def find_flux_maya_traces(version: str) -> list[Path]:
    """FLUX shelves (current and older names) and shelf icons in the prefs of Maya *version*."""
    return _kit().maya.find_traces(version)


def remove_flux_maya_traces(version: str) -> list[str]:
    """Delete the FLUX shelves and icons of Maya *version* (FLUX uninstaller)."""
    return _kit().maya.remove_traces(version)


# ── Houdini HDAs ──────────────────────────────────────────────────────────────


def install_hdas(version: str) -> tuple[bool, str]:
    """Install the FLUX HDAs of Houdini *version*: built live when Houdini answers, else the staged copies."""
    return _kit().hdas.install(version)


def remove_hdas(version: str) -> tuple[bool, str]:
    """Remove the FLUX HDAs from every otls folder of Houdini *version*."""
    return _kit().hdas.remove(version)


def is_hda_installed(version: str) -> bool:
    """True when every FLUX HDA is in one otls folder of Houdini *version*."""
    return _kit().hdas.is_installed(version)


def ensure_hdas_in_session() -> dict[str, object]:
    """Build the FLUX HDAs the connected Houdini lacks (called once per connection by the Houdini ping)."""
    return _kit().hdas.ensure_in_session()


# ── ZBrush interface ──────────────────────────────────────────────────────────


def zbrush_versions() -> list[str]:
    """The ZBrush versions of this machine."""
    return _kit().zbrush.versions()


def zbrush_ui_is_installed(version: str) -> bool:
    """True when ZBrush *version* reads the FLUX interface."""
    return _kit().zbrush.is_installed(version)


def remove_zbrush_ui(version: str) -> tuple[bool, str]:
    """Give the artist's interface back to ZBrush *version*."""
    return _kit().zbrush.remove(version)


# ── Old FLUX files after a reinstall ──────────────────────────────────────────


def stale_files(dcc: str, version: str) -> list[dict[str, str]]:
    """[{path, reason}] of the old FLUX files of *dcc* *version*; only FLUX's own files are ever listed."""
    return _kit().stale_files(version).scan(dcc, version)


def remove_stale_files(dcc: str, version: str, paths: Sequence[str]) -> dict[str, list[str]]:
    """Delete the *paths* a fresh scan still lists. Returns {removed, skipped, failed}."""
    return _kit().stale_files(version).remove(dcc, version, paths)


# ── Wiring ────────────────────────────────────────────────────────────────────


def _kit() -> ShelfKit:
    return assemble(
        prefs=_ConfigPrefs(),
        houdini=_FluxHoudini(),
        build_hda=_build_hda,
        bridges=_FluxBridges(),
        dirs=UserDirs(environment=os.environ, documents=dcc_api.documents_dir(), home=Path.home()),
        resources=RESOURCES,
        staging=HDA_STAGING_DIR,
    )


class _ConfigPrefs:
    """The per-machine config of FLUX, read at call time."""

    def get(self, key: str) -> object:
        return config.get(key)

    def set(self, key: str, value: object) -> None:
        config.set(key, value)


class _FluxHoudini:
    """The live Houdini sessions, through the Houdini driver."""

    def is_connected(self) -> bool:
        return dcc_api.houdini_client().is_connected()

    def run(self, code: str, timeout: float) -> HoudiniReply:
        return _run(dcc_api.houdini_client(), code, timeout)

    def open_ports(self) -> list[int]:
        # Loaded at call time: the instance scan probes ports, loading it at backend start is not wanted.
        instances = cast(
            "list[dict[str, object]]", importlib.import_module("core.dcc_instances").scan_instances("Houdini")
        )
        ports: list[int] = []
        for instance in instances:
            if instance.get("connected"):
                ports.append(int(str(instance["port"])))
        return ports

    def run_on(self, port: int, code: str, timeout: float) -> HoudiniReply:
        return _run(dcc_api.houdini_session(port), code, timeout)


def _build_hda(module: str, function: str, output: str) -> dict[str, object]:
    return dcc_api.houdini_hda_builder(module, function)(output)


class _FluxBridges:
    """The Unreal, ZBrush and Maya drivers, and the launcher's list of Unreal editors."""

    def unreal_editors(self) -> dict[str, str]:
        # The launcher door is loaded at call time: the tests patch its list of candidates.
        from features.launcher.api import list_dcc_candidates  # noqa: PLC0415

        editors: dict[str, str] = {}
        for exe in list_dcc_candidates("unreal"):
            version = dcc_api.unreal_engine_association(exe)
            if version and version not in editors:
                editors[version] = exe
        return editors

    def unreal_project_engine(self) -> str | None:
        unreal = dcc_api.autostart("unreal")
        if not unreal.is_installed():
            return None
        return unreal.project_engine()

    def install_unreal(self, exe: str) -> tuple[bool, str]:
        result = dcc_api.autostart("unreal").install(exe)
        return bool(result["success"]), str(result["message"])

    def remove_unreal(self) -> tuple[bool, str]:
        result = dcc_api.autostart("unreal").uninstall()
        return bool(result["success"]), str(result["message"])

    def zbrush_data_dirs(self) -> list[Path]:
        return dcc_api.zbrush_data_dirs()

    def install_zbrush_bridge(self) -> tuple[bool, str]:
        result: object = dcc_api.autostart("zbrush").install(None)
        if isinstance(result, dict):
            reply = cast("dict[str, object]", result)
            return bool(reply.get("success")), str(reply)
        return bool(result), str(result)

    def refresh_maya_autostart(self) -> dict[str, object] | None:
        maya = dcc_api.autostart("maya")
        if not maya.is_installed():
            return None
        return maya.install()


class _CodeRunner(Protocol):
    def run(self, code: str, timeout: float = ...) -> object: ...


def _run(client: _CodeRunner, code: str, timeout: float) -> HoudiniReply:
    # The driver answers a plain JSON dict with untyped keys.
    return cast("HoudiniReply", client.run(code, timeout=timeout))

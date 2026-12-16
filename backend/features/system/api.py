"""Public door of system: the only module other code imports from features.system.

The engine is the flux_system brick (bricks/flux_system): the disk page read from the per-project pipeline index
(ADR 0093), the manuals copied into FLUX_DOC (ADR 0049), the Flows manual built from docs/user/flows, and the
uninstall cleanup run by the FLUX uninstaller. This door plugs into it what only the FLUX backend knows: the projects
folder, the setup folder name, FLUX_DOC and FLUX_UPDATE of the workspace, the bundled manuals, the DCC drivers
(dcc.api), the shelf installer (features.shelf_manager.api) and the DCC exe paths of the user settings.

The services are built at each call, so a test that patches core.paths, core.config or this module's names (the
bundled manuals, the machine folders) is followed.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from core import config, paths
from core.constants import SETUP_DIR
from dcc import api as dcc_api
from flux_system import (
    FLOWS_FILENAME,
    MANUAL_FILENAME,
    DccDriver,
    DiskUsage,
    FlowsManual,
    HoudiniDriver,
    IndexData,
    ManualShelf,
    OptionalDir,
    PipelineIndexes,
    Uninstaller,
)
from flux_system.infrastructure.machine_folders import app_data_dirs, temp_traces

if TYPE_CHECKING:
    from types import ModuleType

__all__ = [
    "FLOWS_DOCS_DIR",
    "FLOWS_FILENAME",
    "FLOWS_SOURCE",
    "MANUAL_FILENAME",
    "MANUAL_SOURCE",
    "build_flows_manual",
    "build_pipeline_index",
    "ensure_manual_in_flux_root",
    "ensure_manual_in_root",
    "load_pipeline_index",
    "manual_path",
    "pipeline_index_path",
    "refresh_disk_usage",
    "run_cleanup_cli",
    "scan_disk_usage",
    "uninstall_plan",
    "write_flows_manual",
    "write_pipeline_index",
]

_BACKEND = Path(__file__).resolve().parents[2]
# The manuals shipped with the app (backend/resources/manual, same place when frozen).
MANUAL_DIR = _BACKEND / "resources" / "manual"
MANUAL_SOURCE = MANUAL_DIR / MANUAL_FILENAME
FLOWS_SOURCE = MANUAL_DIR / FLOWS_FILENAME
# The Markdown of the Flows manual; not shipped in a frozen build.
FLOWS_DOCS_DIR = _BACKEND.parent / "docs" / "user" / "flows"

DEFAULT_LIMIT = 200


# ── Disk usage and the pipeline index ─────────────────────────────────────────


def scan_disk_usage(project: str | None = None, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """Heaviest files of DOSSIER_PROJETS (or one project) as of the last refresh: reads the indexes only."""
    return _disk_usage().scan(project, limit)


def refresh_disk_usage(project: str | None = None, limit: int = DEFAULT_LIMIT, *, author: str) -> dict[str, Any]:
    """ "Recharger": walk the projects in scope, rewrite their index, return the fresh view."""
    return _disk_usage().refresh(project, limit, author=author)


def load_pipeline_index(project: str | Path) -> IndexData | None:
    """The last index of *project*, None if missing, unreadable or malformed (then walk the disk)."""
    return _indexes().load(project)


def build_pipeline_index(project: str | Path, author: str) -> IndexData:
    """Walk *project* and return its index; nothing is written."""
    return _indexes().build(project, author)


def write_pipeline_index(project: str | Path, index: IndexData) -> None:
    """Replace the index of *project* in one step (OSError raised, the previous one stays)."""
    _indexes().write(project, index)


def pipeline_index_path(project: str | Path) -> Path:
    """Where the index of *project* lives."""
    return _indexes().index_path(project)


# ── Manuals ───────────────────────────────────────────────────────────────────


def ensure_manual_in_root(root: Path, source: Path | None = None) -> Path | None:
    """Manuals into <root>/FLUX_DOC, old copy out of <root>/FLUX_UPDATE; *source* replaces the bundled FLUX manual."""
    return _manual_shelf(source).ensure_in_root(root)


def ensure_manual_in_flux_root() -> Path | None:
    """Same as ensure_manual_in_root, on the configured FLUX_ROOT (no-op before first launch)."""
    return _manual_shelf().ensure_in_workspace()


def manual_path(doc: str = "flux") -> Path | None:
    """The manual to show (*doc*: flux or flows): the bundled copy, else the FLUX_DOC copy of the workspace."""
    return _manual_shelf().manual_path(doc)


def build_flows_manual() -> str:
    """The Flows manual page built from docs/user/flows (dev tree only)."""
    return FlowsManual(FLOWS_DOCS_DIR, MANUAL_DIR).build_html()


def write_flows_manual() -> Path:
    """Rebuild resources/manual/FLUX_Flows.html from docs/user/flows and return its path."""
    return FlowsManual(FLOWS_DOCS_DIR, MANUAL_DIR).write()


# ── Uninstall ─────────────────────────────────────────────────────────────────


def uninstall_plan() -> dict[str, Any]:
    """What "Desinstaller FLUX" would remove on this machine, and what it keeps. Reads only."""
    return _uninstaller().plan()


def run_cleanup_cli() -> int:
    """Entry of `flux_backend.exe --uninstall-cleanup`; always 0 so the uninstaller still removes the app."""
    return _uninstaller().run_cleanup_cli()


# ── Wiring, built at each call ────────────────────────────────────────────────


def _indexes() -> PipelineIndexes:
    return PipelineIndexes(SETUP_DIR)


def _disk_usage() -> DiskUsage:
    return DiskUsage(projects_dir=paths.get_projects_dir, indexes=_indexes())


def _manual_shelf(source: Path | None = None) -> ManualShelf:
    return ManualShelf(
        manual_source=source or MANUAL_SOURCE,
        flows_source=FLOWS_SOURCE,
        doc_dir=_workspace_dir(paths.get_doc_dir),
        update_dir=_workspace_dir(paths.get_update_dir),
    )


def _workspace_dir(folder_of_root: Callable[[], Path]) -> OptionalDir:
    """A folder of the workspace, None while FLUX has no root (first launch)."""

    def folder() -> Path | None:
        if paths.get_flux_root() is None:
            return None
        return folder_of_root()

    return folder


def _uninstaller() -> Uninstaller:
    return Uninstaller(
        dcc=_FluxDcc(),
        shelves=_FluxShelves(),
        exe_path=_exe_path,
        app_data=app_data_dirs,
        temp=temp_traces,
    )


def _exe_path(dcc_key: str) -> str | None:
    """The exe the user set for a DCC key; None when unset or the settings cannot be read."""
    try:
        dcc_paths = cast("dict[str, str | None]", config.get("dcc_paths", {}) or {})
    except Exception:  # noqa: BLE001  settings unreadable: every DCC uninstall works without an exe
        return None
    return dcc_paths.get(dcc_key)


class _FluxDcc:
    """The DCC drivers of dcc.api, read at each call."""

    def autostart(self, dcc_key: str) -> DccDriver:
        return cast("DccDriver", _driver(dcc_key))

    def houdini(self) -> HoudiniDriver:
        return cast("HoudiniDriver", _driver("houdini"))

    def startup_files(self, dcc_key: str) -> list[Path]:
        return dcc_api.startup_files(dcc_key)

    def painter_installed_presets(self) -> list[Path]:
        return dcc_api.painter_installed_presets()

    def painter_remove_presets(self) -> list[str]:
        return dcc_api.painter_remove_presets()

    def marvelous_pylib_dir(self) -> Path:
        return dcc_api.marvelous_pylib_dir()

    def documents_dir(self) -> Path:
        return dcc_api.documents_dir()


def _driver(dcc_key: str) -> ModuleType:
    return dcc_api.autostart(dcc_key)


class _FluxShelves:
    """The shelf installer of features.shelf_manager, imported at each call (it pulls in the DCC shelf code)."""

    def installed_dcc_versions(self, dcc: str) -> list[str]:
        from features.shelf_manager import api as shelf_api  # noqa: PLC0415  shelf code only when an uninstall asks

        return list(shelf_api.installed_dcc_versions(dcc))

    def find_flux_maya_traces(self, version: str) -> list[Path]:
        from features.shelf_manager import api as shelf_api  # noqa: PLC0415  same reason

        return shelf_api.find_flux_maya_traces(version)

    def remove_flux_maya_traces(self, version: str) -> list[str]:
        from features.shelf_manager import api as shelf_api  # noqa: PLC0415  same reason

        return shelf_api.remove_flux_maya_traces(version)

    def zbrush_versions(self) -> list[str]:
        from features.shelf_manager import api as shelf_api  # noqa: PLC0415  same reason

        return list(shelf_api.zbrush_versions())

    def zbrush_ui_is_installed(self, version: str) -> bool:
        from features.shelf_manager import api as shelf_api  # noqa: PLC0415  same reason

        return bool(shelf_api.zbrush_ui_is_installed(version))

    def remove_zbrush_ui(self, version: str) -> tuple[bool, str]:
        from features.shelf_manager import api as shelf_api  # noqa: PLC0415  same reason

        done, message = shelf_api.remove_zbrush_ui(version)
        return bool(done), str(message)

"""Public door of settings: the only module other code imports from features.settings.

The engine is the flux_settings brick (bricks/flux_settings): the advanced switches of this machine (saved in the
prefs, applied to the environment the publish code reads, decision D1) and the editable part of project.json
(ADR 0006). This door plugs into it what only the FLUX backend knows: the per-machine config, os.environ, the value
each FLUX module reads for a switch, project.json healed and schema checked by the folder manager, and the LAST modes.

The services are built at each call, so a test that patches core.config is followed. The function names are the ones
callers used before the brick existed.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from core import config
from core.publish_store.last_pointer import DEFAULT_LINK_THRESHOLD_GB, MODES
from flux_runtime.json_files import write_json
from flux_settings import (
    SWITCHES,
    MachineSwitches,
    ProjectSettings,
    SettingError,
    Switch,
    check_value,
    env_text,
)

from features.folder_manager.api import ensure_project_config, project_config_path, validate_project_config

__all__ = [
    "SWITCHES",
    "SettingError",
    "Switch",
    "apply_saved_switches",
    "check_value",
    "current_value",
    "env_text",
    "launch_environment",
    "read_project_settings",
    "read_switches",
    "save_switches",
    "write_project_settings",
]

# Env vars present when the backend started (dev .bat, CI): restored when a saved value is cleared.
launch_environment: dict[str, str] = {}


def apply_saved_switches() -> list[str]:
    """At backend start: put the saved switches in the env, unless set at launch. Returns the names applied."""
    return _machine_switches().apply_saved()


def read_switches() -> dict[str, dict[str, object]]:
    """{name: {"value", "saved", "env", "source": "page" | "lancement" | "defaut"}}."""
    return _machine_switches().read()


def save_switches(values: Mapping[str, object]) -> dict[str, dict[str, object]]:
    """Save and apply *values* ({name: value, or None to go back to the default}); raises SettingError."""
    return _machine_switches().save(values)


def read_project_settings(project_path: str | Path) -> dict[str, object]:
    """The editable part of project.json, its id (read only), the LAST modes and the healing warnings."""
    return _project_settings().read(Path(project_path))


def write_project_settings(project_path: str | Path, patch: Mapping[str, object]) -> dict[str, object]:
    """Merge *patch* into project.json after validation; raises SettingError, the file untouched then."""
    return _project_settings().write(Path(project_path), patch)


def current_value(name: str) -> object:
    """The value of switch *name* as the FLUX code sees it right now."""
    # Each module reads its own switch; loaded at call time as before the brick, so loading this door at backend
    # start pulls in neither Flows, flux_actions nor Houdini work.
    from core.publish_store import copy_limits  # noqa: PLC0415
    from flux_actions import switch  # noqa: PLC0415
    from flux_flows import events as flows_events  # noqa: PLC0415
    from flux_flows import scheduler as flows_scheduler  # noqa: PLC0415

    from features.houdini_work import api as houdini_work_api  # noqa: PLC0415

    readers = {
        "conform_tx": switch.conform_tx_enabled,
        "conform_tx_colorconvert": switch.conform_tx_colorconvert,
        "proxy_usd": switch.proxy_usd_enabled,
        "proxy_reduction": switch.proxy_usd_reduction,
        "portable_paths": switch.portable_paths_enabled,
        "publish_max_parallel": copy_limits.max_parallel,
        "publish_max_mbps": copy_limits.max_mbps,
        "flows_hooks": flows_events.hooks_enabled,
        "flows_scheduler": flows_scheduler.enabled,
        "houdini_autosave_minutes": houdini_work_api.autosave_interval_minutes,
        "houdini_backup_keep_days": houdini_work_api.backup_keep_days,
    }
    return readers[name]()


def _machine_switches() -> MachineSwitches:
    return MachineSwitches(
        prefs=_ConfigPrefs(),
        environment=os.environ,
        launch_environment=launch_environment,
        effective_value=current_value,
    )


def _project_settings() -> ProjectSettings:
    return ProjectSettings(
        files=_FluxProjectFiles(),
        last_modes=MODES,
        default_link_threshold_gb=DEFAULT_LINK_THRESHOLD_GB,
    )


class _ConfigPrefs:
    """The per-machine config of FLUX, read at each call."""

    def get(self, key: str) -> object:
        value: object = config.get(key)
        return value

    def set(self, key: str, value: object) -> None:
        config.set(key, value)


class _FluxProjectFiles:
    """project.json as the folder manager keeps it: healed on read, checked against its schema."""

    def load(self, project: Path) -> tuple[dict[str, object], list[str]]:
        data, warnings = ensure_project_config(project)
        return dict(data), warnings

    def schema_errors(self, data: dict[str, object]) -> list[str]:
        return validate_project_config(data)

    def save(self, project: Path, data: dict[str, object]) -> bool:
        return write_json(project_config_path(project), data)

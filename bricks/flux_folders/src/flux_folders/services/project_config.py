"""project.json of a project (ADR 0006, 0011): stable identity and project-wide settings.

Holds the project_id (base of the logical keys, ADR 0004) and the settings (fps, resolution, USD units, OCIO, env,
storage, texturing, work profiles). Created by create_project and at the first open of an existing project.
Creation is exclusive (O_EXCL) then re-read, so two machines opening the same synced project at once end up with one
project_id. OneDrive conflict copies ("project-PC.json") are detected: the oldest project_id wins and is reported.
A broken file is moved aside as project.corrupt-<stamp>.json, never lost; one another program holds is left alone.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import cast

from flux_runtime import json_files
from flux_runtime.files import retry_refused
from flux_runtime.logs import get_logger

from flux_folders.core.ports import IdentityCreated, JsonObject, ProjectSetup
from flux_folders.core.project_schema import (
    default_project_config,
    heal,
    merge_settings,
    sanitize_work_profiles,
    validate_project_config,
    work_profiles_of,
)

log = get_logger(__name__)

WRITE_FAILED = "project.json : ecriture impossible"


class ProjectConfigs:
    """Reads, creates, heals and edits project.json in the pipe's setup folder (atomic, locked JSON writes)."""

    def __init__(self, setup: ProjectSetup, on_identity_created: IdentityCreated) -> None:
        self._setup = setup
        self._on_identity_created = on_identity_created

    def path(self, project_path: Path) -> Path:
        """Where project.json of *project_path* lives."""
        return self._setup.config_path(project_path)

    def read(self, project_path: Path) -> JsonObject | None:
        """project.json content, None when absent, unreadable or empty."""
        path = self.path(project_path)
        if not path.is_file():
            return None
        data = json_files.read_json(path)
        if isinstance(data, dict) and data:
            return cast("JsonObject", data)
        return None

    def ensure(self, project_path: Path) -> tuple[JsonObject, list[str]]:
        """Create or heal project.json; (config, warnings).

        Idempotent: never changes an existing project_id (except to adopt the oldest one of a OneDrive conflict copy),
        only fills missing keys with defaults.
        """
        project_path = Path(project_path)
        path = self.path(project_path)
        warnings: list[str] = []

        created = False
        if not path.is_file():
            created = create_exclusive(path, default_project_config())

        data = self.read(project_path)
        if data is None:
            try:
                data = cast("JsonObject", json_files.read_json_for_update(path))
            except json_files.BrokenJsonError as exc:
                log.warning("%s: %s", project_path.name, exc)
            except OSError as exc:
                # Held by another program for now: taken for a broken file, the project would lose its identity.
                warnings.append(f"project.json tenu par un autre programme, laisse tel quel : {exc}")
                return default_project_config(), warnings

        if not data:
            # Present but empty or corrupt: keep the bad file aside, never lose it.
            backup = path.with_name(f"{path.stem}.corrupt-{_stamp()}{path.suffix}")
            try:
                retry_refused(lambda: os.replace(path, backup))
                warnings.append(f"project.json illisible, sauvegarde : {backup.name}")
            except OSError as exc:
                warnings.append(f"project.json illisible et non deplacable : {exc}")
                return default_project_config(), warnings
            created = create_exclusive(path, default_project_config()) or created
            data = self.read(project_path) or default_project_config()

        healed = heal(data)
        adopted = self._adopt_oldest_conflict_copy(path, healed, warnings)
        if healed != data or adopted:
            if json_files.write_json(path, healed):
                log.info("project.json healed for %s", project_path.name)
            else:
                warnings.append("project.json : ecriture de la reparation impossible")

        warnings.extend(f"project.json invalide : {error}" for error in validate_project_config(healed))
        for warning in warnings:
            log.warning("%s (%s)", warning, project_path.name)
        if created or adopted:
            self._notify_identity_created()
        return healed, warnings

    def write_settings(self, project_path: Path, settings: object) -> JsonObject:
        """Merge *settings* (top-level keys) into project.json and return the new config.

        Identity keys are never taken from *settings*. ValueError when the result does not match the schema, OSError
        when the file cannot be written.
        """
        if not isinstance(settings, dict):
            raise ValueError("settings must be a JSON object")
        config, _warnings = self.ensure(project_path)
        merged = merge_settings(config, cast("JsonObject", settings))
        errors = validate_project_config(merged)
        if errors:
            raise ValueError("; ".join(errors))
        if not json_files.write_json(self.path(project_path), merged):
            raise OSError(WRITE_FAILED)
        return merged

    def work_profiles(self, project_path: Path) -> list[JsonObject]:
        """Work profiles shared by the project (project.json "ui.work_profiles")."""
        return work_profiles_of(self.read(project_path))

    def write_work_profiles(self, project_path: Path, profiles: object) -> list[JsonObject]:
        """Replace the project's shared work profiles, keeping every other key; OSError when not written."""
        config, _warnings = self.ensure(project_path)
        clean = sanitize_work_profiles(profiles)
        ui_value = config.get("ui")
        ui = dict(cast("JsonObject", ui_value)) if isinstance(ui_value, dict) else {}
        ui["work_profiles"] = clean
        config["ui"] = ui
        if not json_files.write_json(self.path(project_path), config):
            raise OSError(WRITE_FAILED)
        return clean

    def set_painter_presets(self, project_path: Path, names: list[str]) -> None:
        """Record the Painter export presets the project uses (project.json "texturing")."""
        config = self.read(project_path) or {}
        texturing_value = config.get("texturing")
        texturing = cast("JsonObject", texturing_value) if isinstance(texturing_value, dict) else {}
        presets: list[str] = []
        for name in names:
            if str(name).strip():
                presets.append(str(name))
        texturing["painter_presets"] = presets
        config["texturing"] = texturing
        self.path(project_path).write_text(json.dumps(config, indent=2), encoding="utf-8")

    def _notify_identity_created(self) -> None:
        """New project identity: let a logical-key backend move this project's keys (U2)."""
        try:
            self._on_identity_created()
        except Exception as exc:  # noqa: BLE001  the pipe's hook never breaks the config
            log.warning("Logical key migration after project.json creation skipped: %s", exc)

    def _adopt_oldest_conflict_copy(self, path: Path, data: JsonObject, warnings: list[str]) -> bool:
        """Look for OneDrive conflict copies (project-*.json); adopt the oldest project_id."""
        candidates: list[JsonObject] = []
        for copy in sorted(path.parent.glob(f"{path.stem}-*{path.suffix}")):
            other = json_files.read_json(copy)
            if isinstance(other, dict) and isinstance(cast("JsonObject", other).get("project_id"), str):
                candidates.append({"file": copy.name, **cast("JsonObject", other)})
        if not candidates:
            return False

        names = ", ".join(str(candidate["file"]) for candidate in candidates)
        warnings.append(f"copies de conflit project.json detectees : {names}")
        oldest = min([{"file": path.name, **data}, *candidates], key=_created_at)
        if oldest["project_id"] == data["project_id"]:
            return False
        warnings.append(f"project_id du plus ancien adopte ({oldest['file']})")
        data["project_id"] = oldest["project_id"]
        if oldest.get("created_at"):
            data["created_at"] = oldest["created_at"]
        return True


def create_exclusive(path: Path, data: JsonObject) -> bool:
    """Write *data* only if *path* does not exist yet (O_EXCL); False when it existed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    log.info("project.json created: %s", path)
    return True


def is_direct_project_dir(project_path: Path, projects_root: Path) -> bool:
    """True if *project_path* is an existing direct child of *projects_root* (no '..')."""
    try:
        resolved = Path(project_path).resolve()
        return resolved.is_dir() and resolved.parent == Path(projects_root).resolve()
    except OSError:
        return False


def _created_at(entry: JsonObject) -> str:
    return str(entry.get("created_at") or "9999")


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")

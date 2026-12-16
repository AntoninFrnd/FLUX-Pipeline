"""ProjectSettings: read and change the editable part of a project's project.json."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_settings.core.errors import SettingError
from flux_settings.core.ports import ProjectFiles
from flux_settings.core.project_settings import editable_values, merge, unknown_keys, value_errors

log = get_logger(__name__)


@dataclass(frozen=True)
class ProjectSettings:
    """The settings page's view of project.json and its validated writes."""

    files: ProjectFiles
    # LAST storage modes the pipe knows (ADR 0017) and its default link threshold.
    last_modes: tuple[str, ...]
    default_link_threshold_gb: float

    def read(self, project: Path) -> dict[str, object]:
        """The editable values, the project id (read only), the LAST modes and the warnings of reading the file."""
        data, warnings = self.files.load(project)
        return {
            "project_id": data.get("project_id", ""),
            "values": editable_values(data, self.default_link_threshold_gb),
            "last_modes": list(self.last_modes),
            "warnings": warnings,
        }

    def write(self, project: Path, patch: Mapping[str, object]) -> dict[str, object]:
        """Merge *patch* into project.json after validation and return the new view.

        Raises SettingError with every problem found; the file is untouched then.
        """
        unknown = unknown_keys(patch)
        if unknown:
            raise SettingError("reglages non modifiables ici : " + ", ".join(unknown))

        current, _warnings = self.files.load(project)
        merged = merge(current, patch)
        errors = self.files.schema_errors(merged) + value_errors(merged, self.last_modes)
        if errors:
            raise SettingError(" ; ".join(errors))

        if not self.files.save(project, merged):
            raise SettingError("ecriture de project.json impossible")
        log.info("project.json updated (%s): %s", project.name, sorted(patch))
        return self.read(project)

"""Read the dispatcher settings files: the pipe file, then the project file over it.

Where the two files are is the caller's business (the FLUX backend: config/dispatcher.json and
<project>/_flux_setup/dispatcher.json). A missing file means "nothing to change": no file at all gives
backend "local".
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from flux_runtime.json_files import read_json

from flux_dispatcher.core.settings import DEFAULTS, Settings, SettingsError, check_settings, merge_settings

FILE_NAME = "dispatcher.json"


@dataclass(frozen=True)
class SettingsFiles:
    """The two settings files of a project; None = no such file for this caller."""

    pipe: Path | None = None
    project: Path | None = None


def load_settings(files: SettingsFiles) -> Settings:
    """The effective settings: defaults, then the pipe file, then the project file."""
    settings = merge_settings(DEFAULTS, _read(files.pipe))
    settings = merge_settings(settings, _read(files.project))
    return check_settings(settings, _source_name(files))


def _read(path: Path | None) -> Settings:
    if path is None or not path.is_file():
        return {}

    data = read_json(path)
    if not isinstance(data, dict):
        raise SettingsError(f"{path} : un objet JSON est attendu")
    return data


def _source_name(files: SettingsFiles) -> str:
    """The file an error should point at: the project file when it exists, else the pipe file."""
    if files.project is not None and files.project.is_file():
        return str(files.project)
    return str(files.pipe or FILE_NAME)

"""The dispatcher settings: defaults, the project file over the pipe file, and the program white list.

Pure rules, no file access (infrastructure/settings_files.py reads the files). Keys are stable (ADR 0004):
never rename them, only add new ones. The Tractor connection settings stay in the project render.json
(ADR 0015), read by the Tractor backend: one source for Tractor.
"""

from __future__ import annotations

import copy
from typing import Any, cast

from flux_dispatcher.core.jobs import DispatchError

SCHEMA_VERSION = 1
BACKENDS = ("local", "tractor")

# The only executables a job may start, per backend: a white list, no shell, no free command.
DEFAULT_PROGRAMS: dict[str, dict[str, str]] = {
    "husk": {"local": "husk", "tractor": "husk"},
    "hython": {"local": "hython", "tractor": "hython"},
    "mayapy": {"local": "mayapy", "tractor": "mayapy"},
}

DEFAULTS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "backend": "local",
    "local": {"max_parallel": 2},
    "programs": DEFAULT_PROGRAMS,
    "priority": 100,
    "chunk_size": 5,
}

# The settings are a JSON document, kept as such: the keys are the file format.
Settings = dict[str, Any]


class SettingsError(DispatchError):
    """The dispatcher settings are wrong. The message says which file and key."""


def merge_settings(base: Settings, override: Settings) -> Settings:
    """*override* over *base*, key by key; the dict sections one level deeper.

    "programs" goes one more level down: a project can change the executable of one backend of one
    program without repeating the others.
    """
    merged = copy.deepcopy(base)

    for key, value in override.items():
        section = _as_section(value)
        if key == "programs" and section is not None:
            _merge_programs(merged.setdefault("programs", {}), section)
        elif section is not None and _as_section(merged.get(key)) is not None:
            merged[key] = {**merged[key], **section}
        else:
            merged[key] = value

    return merged


def check_settings(settings: Settings, where: str) -> Settings:
    """*settings* with its numbers made valid; a wrong backend or value names the file *where*."""
    if settings.get("backend") not in BACKENDS:
        raise SettingsError(f"{where} : backend `{settings.get('backend')}` inconnu ({', '.join(BACKENDS)})")

    try:
        settings["local"]["max_parallel"] = max(1, int(settings["local"].get("max_parallel", 2)))
        settings["priority"] = int(settings.get("priority", 100))
        settings["chunk_size"] = max(1, int(settings.get("chunk_size", 5)))
    except (TypeError, ValueError, KeyError) as exc:
        raise SettingsError(f"{where} : valeur invalide ({exc})") from exc

    return settings


def program_executable(settings: Settings, program: str, backend: str) -> str:
    """The executable of *program* for *backend*; a program not declared is refused."""
    programs = _as_section(settings.get("programs")) or {}
    entry = _as_section(programs.get(program))

    if entry is None or not entry.get(backend):
        declared = ", ".join(sorted(programs)) or "aucun"
        raise SettingsError(
            f"Programme `{program}` non autorise pour le backend {backend} : declare-le dans `programs` "
            f"de CONFIG/dispatcher.json (declares : {declared})"
        )

    return str(entry[backend])


def _merge_programs(programs: dict[str, dict[str, str]], override: Settings) -> None:
    for name, by_backend in override.items():
        section = _as_section(by_backend)
        if section is None:
            continue
        executables = {str(backend): str(executable) for backend, executable in section.items()}
        programs[name] = {**programs.get(name, {}), **executables}


def _as_section(value: object) -> Settings | None:
    """*value* as a JSON object (a section of the settings), None when it is anything else."""
    if isinstance(value, dict):
        return cast("Settings", value)
    return None

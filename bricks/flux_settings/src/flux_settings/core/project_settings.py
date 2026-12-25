"""The editable part of a project's project.json (ADR 0006): which keys, how a change merges, which values pass.

Only PROJECT_KEYS can be changed here (fps, resolution, USD units, OCIO, env, LIVE storage of ADR 0017);
project_id, schema_version and created_at never change. The pipe's own schema check runs beside these rules.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

PROJECT_KEYS = ("fps", "resolution", "usd", "ocio_config", "env", "storage")

# Objects a change replaces whole: a key removed from them must go away, not survive a merge.
_REPLACED_WHOLE = ("env", "live_mode", "added_steps")

ProjectData = dict[str, object]


def editable_values(data: ProjectData, default_link_threshold_gb: float) -> ProjectData:
    """The values the settings page shows, with the defaults of missing USD and storage keys."""
    usd = _as_object(data.get("usd"))
    storage = _as_object(data.get("storage"))
    return {
        "fps": data.get("fps"),
        "resolution": data.get("resolution"),
        "usd": {
            "meters_per_unit": usd.get("meters_per_unit"),
            "up_axis": usd.get("up_axis"),
            "added_steps": usd.get("added_steps") or {},
        },
        "ocio_config": data.get("ocio_config", ""),
        "env": data.get("env") or {},
        "storage": {
            "live_mode": storage.get("live_mode") or {},
            "live_link_threshold_gb": storage.get("live_link_threshold_gb", default_link_threshold_gb),
        },
    }


def unknown_keys(patch: Mapping[str, object]) -> list[str]:
    """The keys of *patch* that cannot be changed here."""
    return [key for key in patch if key not in PROJECT_KEYS]


def merge(base: Mapping[str, object], patch: Mapping[str, object]) -> ProjectData:
    """*base* with *patch* applied; nested objects merge, except those a change replaces whole."""
    merged = dict(base)
    for key, value in patch.items():
        current = merged.get(key)
        if isinstance(value, dict) and isinstance(current, dict) and key not in _REPLACED_WHOLE:
            merged[key] = merge(cast("dict[str, object]", current), cast("dict[str, object]", value))
        else:
            merged[key] = value
    return merged


def value_errors(data: ProjectData, live_modes: tuple[str, ...]) -> list[str]:
    """The errors of the storage and env values, which the project.json schema does not check."""
    errors: list[str] = []
    storage = _as_object(data.get("storage"))

    modes = storage.get("live_mode", {})
    if not isinstance(modes, dict):
        errors.append("storage/live_mode : objet {extension: mode} attendu")
    else:
        for extension, mode in cast("dict[str, object]", modes).items():
            if mode not in live_modes:
                errors.append(f"storage/live_mode/{extension} : {mode!r} n'est pas un mode ({', '.join(live_modes)})")

    threshold = storage.get("live_link_threshold_gb")
    if threshold is not None and not _is_positive_number(threshold):
        errors.append("storage/live_link_threshold_gb : nombre positif attendu")

    env = data.get("env", {})
    if isinstance(env, dict) and not all(isinstance(text, str) for text in cast("dict[str, object]", env).values()):
        errors.append("env : valeurs texte attendues")

    return errors


def _as_object(value: object) -> ProjectData:
    """*value* when it is a JSON object, else an empty one (a hand-edited file may hold anything)."""
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _is_positive_number(value: object) -> bool:
    # bool is an int for Python: not a threshold.
    return not isinstance(value, bool) and isinstance(value, (int, float)) and value > 0

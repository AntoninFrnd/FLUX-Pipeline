"""The rules of project.json (ADR 0006, 0011): schema, defaults, healing, work profiles.

No Python expressions in the config (ADR 0006): plain JSON values only. The "advanced settings" window of a new
project is generated from PROJECT_SCHEMA: every property shows up with its "title", except those flagged
"x-flux-hidden" (identity or settings edited elsewhere). A new option = a property here (with a title) + its default
in default_project_config().
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import cast

from flux_folders.core.ports import JsonObject

SCHEMA_VERSION = 1
DEFAULT_RESOLUTION = (1920, 1080)
DEFAULT_FPS = 24

PROJECT_SCHEMA: JsonObject = {
    "type": "object",
    "required": ["project_id", "schema_version", "usd"],
    "properties": {
        "project_id": {"type": "string", "minLength": 1, "x-flux-hidden": True},
        "schema_version": {"type": "integer", "minimum": 1, "x-flux-hidden": True},
        "created_at": {"type": "string", "x-flux-hidden": True},
        "fps": {"type": "number", "exclusiveMinimum": 0, "title": "FPS"},
        "resolution": {
            "type": "array",
            "minItems": 2,
            "maxItems": 2,
            "title": "Résolution",
            "items": {"type": "integer", "minimum": 1},
        },
        "usd": {
            "type": "object",
            "title": "USD",
            "required": ["meters_per_unit", "up_axis"],
            "properties": {
                "meters_per_unit": {"type": "number", "exclusiveMinimum": 0, "title": "Mètres par unité"},
                "up_axis": {"enum": ["Y", "Z"], "title": "Axe vertical"},
            },
        },
        # {launcher key: version} FLUX launches for the whole team; a software left out = the exe of each PC.
        "software_versions": {
            "type": "object",
            "title": "Version des logiciels",
            "additionalProperties": {"type": "string", "minLength": 1},
        },
        # {launcher key: package}, stored for a Rez launch: nothing reads it yet.
        "rez_packages": {
            "type": "object",
            "title": "Packages Rez (enregistrés, pas encore utilisés au lancement)",
            "additionalProperties": {"type": "string"},
        },
        "ocio_config": {"type": "string", "title": "Config OCIO"},
        "env": {"type": "object", "additionalProperties": {"type": "string"}, "title": "Variables d'environnement"},
        "storage": {"type": "object", "x-flux-hidden": True},
        # Painter export presets of the project (Publisher offers only those).
        "texturing": {
            "type": "object",
            "title": "Texturing",
            "properties": {
                "painter_presets": {"type": "array", "items": {"type": "string"}, "title": "Presets d'export Painter"}
            },
        },
        # Publish path of the project (read by flux_flows/switch.py): absent = v1. Temporary, removed once v2
        # (publish by the shipped flows) is validated. No default written in default_project_config(): existing
        # project.json files are not rewritten for it.
        "publish_engine": {
            "enum": ["v1", "v2"],
            "default": "v1",
            "title": "Publish (v1 = chemin actuel, v2 = flows)",
        },
        # Work profiles shared by the project (role presets, see sanitize_work_profiles).
        "ui": {
            "type": "object",
            "x-flux-hidden": True,
            "properties": {"work_profiles": {"type": "array", "items": {"type": "object"}}},
        },
    },
}

# Keys the settings window can never change (project identity).
PROTECTED_KEYS = ("project_id", "schema_version", "created_at")

MAX_WORK_PROFILES = 20
MAX_PROFILE_NAME = 40


def default_project_config() -> JsonObject:
    """A fresh config: new project_id, Houdini reference units."""
    return {
        "project_id": uuid.uuid4().hex,
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "fps": DEFAULT_FPS,
        "resolution": list(DEFAULT_RESOLUTION),
        "usd": {"meters_per_unit": 1.0, "up_axis": "Y"},
        "ocio_config": "",
        "env": {},
        "storage": {},
    }


def validate_project_config(data: object) -> list[str]:
    """The schema errors of *data* (empty list = valid)."""
    if not isinstance(data, dict):
        return ["project.json must be a JSON object"]
    config = cast("JsonObject", data)
    try:
        from jsonschema import Draft202012Validator  # noqa: PLC0415  optional dependency of a stripped env
    except ImportError:  # pragma: no cover - stripped env: minimal check only
        return [] if config.get("project_id") else ["project_id missing"]

    validator = Draft202012Validator(PROJECT_SCHEMA)
    errors: list[str] = []
    # The jsonschema stubs type an instance more narrowly than a parsed JSON object.
    for error in validator.iter_errors(config):  # pyright: ignore[reportUnknownMemberType, reportArgumentType]
        where = "/".join(str(part) for part in error.path) or "<root>"
        errors.append(f"{where}: {error.message}")
    return errors


def heal(data: JsonObject) -> JsonObject:
    """*data* with its missing keys filled by the defaults; every existing value kept."""
    healed = dict(data)
    defaults = default_project_config()
    project_id = healed.get("project_id")
    if not isinstance(project_id, str) or not project_id:
        healed["project_id"] = defaults["project_id"]
    for key, value in defaults.items():
        healed.setdefault(key, value)

    usd = healed.get("usd")
    if isinstance(usd, dict):
        usd_healed = dict(cast("JsonObject", usd))
        for key, value in cast("JsonObject", defaults["usd"]).items():
            usd_healed.setdefault(key, value)
        healed["usd"] = usd_healed
    return healed


def merge_settings(config: JsonObject, settings: JsonObject) -> JsonObject:
    """*config* with the top-level keys of *settings*, identity keys never taken."""
    merged = dict(config)
    for key, value in settings.items():
        if key not in PROTECTED_KEYS:
            merged[str(key)] = value
    return merged


def resolution_of(config: JsonObject | None) -> list[int]:
    """[width, height] of the config, the default when absent or malformed."""
    resolution = (config or {}).get("resolution")
    if not isinstance(resolution, list | tuple):
        return list(DEFAULT_RESOLUTION)

    values = list(cast("list[object]", resolution))
    if len(values) != 2:
        return list(DEFAULT_RESOLUTION)

    for value in values:
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            return list(DEFAULT_RESOLUTION)
    return [cast("int", value) for value in values]


def fps_of(config: JsonObject | None) -> float:
    """The frame rate of the config, the default when absent or malformed."""
    fps = (config or {}).get("fps")
    if not isinstance(fps, int | float) or isinstance(fps, bool) or fps <= 0:
        return DEFAULT_FPS
    return fps


def sanitize_work_profiles(profiles: object) -> list[JsonObject]:
    """Keep only well formed {id, name, prefs} entries with scalar pref values.

    The frontend owns the meaning of each pref and re-validates it; the backend only guarantees the shape so a
    hand-edited project.json can never break the UI.
    """
    if not isinstance(profiles, list):
        return []
    clean: list[JsonObject] = []
    seen: set[str] = set()
    for item in cast("list[object]", profiles):
        if not isinstance(item, dict):
            continue
        entry = cast("JsonObject", item)
        profile_id = str(entry.get("id") or "").strip()
        name = str(entry.get("name") or "").strip()[:MAX_PROFILE_NAME]
        if not profile_id or not name or profile_id in seen:
            continue

        raw_prefs = entry.get("prefs")
        prefs_in = cast("JsonObject", raw_prefs) if isinstance(raw_prefs, dict) else {}
        prefs = {str(key): value for key, value in prefs_in.items() if isinstance(value, str | bool | int | float)}
        seen.add(profile_id)
        clean.append({"id": profile_id, "name": name, "prefs": prefs})
        if len(clean) >= MAX_WORK_PROFILES:
            break
    return clean


def work_profiles_of(config: JsonObject | None) -> list[JsonObject]:
    """The work profiles shared by the project (project.json "ui.work_profiles")."""
    ui = (config or {}).get("ui")
    if not isinstance(ui, dict):
        return []
    return sanitize_work_profiles(cast("JsonObject", ui).get("work_profiles"))

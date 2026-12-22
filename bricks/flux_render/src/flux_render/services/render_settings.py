"""Render settings as the render code uses them: the project's render.json over the studio environment file.

Precedence of a setting: value stored in render.json > studio environment > empty. Every function takes the files
it reads: the host knows where a project keeps render.json and which environment file the studio links to.
"""

from __future__ import annotations

import copy
from contextlib import suppress
from pathlib import Path
from typing import cast

from flux_runtime.json_files import JsonEntry, read_json, write_json

from flux_render.core import studio_env, team_rules
from flux_render.core.studio_env import StudioEnvError
from flux_render.core.team_rules import DEFAULTS, ENV_BACKED, ENV_ONLY, OBJECT_KEYS, SCHEMA_VERSION

# Shipped beside the brick (packaging/backend.spec copies it in frozen mode).
BUNDLED_BRIDGE = Path(__file__).resolve().parents[1] / "farm_scripts" / "flux_tractor_bridge.py"
_EMPTY: tuple[object, ...] = ("", [])


# ── Studio environment file ─────────────────────────────────────────────────


def read_environment(path: Path | None) -> JsonEntry:
    """The studio environment. Never raises: no link, missing or unreadable file = all neutral."""
    if path is None:
        return studio_env.merge(None)
    try:
        return studio_env.merge(read_json(path))
    except Exception:  # noqa: BLE001  unreachable share, bad permissions: the farm settings stay empty
        return studio_env.merge(None)


def write_environment(patch: object, path: Path | None) -> JsonEntry:
    """Validate and merge *patch* ({"name"?, "farm"?}) into the linked file. Raises StudioEnvError."""
    if not isinstance(patch, dict):
        raise StudioEnvError("Environnement : objet attendu")
    if path is None:
        raise StudioEnvError("Aucun fichier d'environnement lie : renseigner le lien du studio d'abord")
    given = cast("JsonEntry", patch)
    unknown = sorted(set(given) - {"name", "farm", "schema_version"})
    if unknown:
        raise StudioEnvError(f"Champ inconnu : {', '.join(unknown)}")

    merged = read_environment(path)
    if "name" in given:
        if not isinstance(given["name"], str):
            raise StudioEnvError("Nom de l'environnement : texte attendu")
        merged["name"] = given["name"].strip()
    if "farm" in given:
        merged["farm"].update(studio_env.check_farm(given["farm"]))
    merged["schema_version"] = studio_env.SCHEMA_VERSION
    if not write_json(path, merged):
        raise StudioEnvError(f"Ecriture impossible : {path}")
    return read_environment(path)


# ── The project's render.json ────────────────────────────────────────────────


def read_settings(path: Path) -> JsonEntry:
    """Stored settings merged over DEFAULTS. Never raises on bad content."""
    raw = team_rules.migrated(read_json(path))
    out = copy.deepcopy(DEFAULTS)
    for key in DEFAULTS:
        if key not in raw:
            continue
        if key in OBJECT_KEYS and isinstance(raw[key], dict):
            out[key] = _object_per_key(key, raw[key])
            continue
        with suppress(ValueError):  # a bad value keeps the default
            out[key] = team_rules.check_value(key, raw[key])
    return out


def _object_per_key(key: str, stored: JsonEntry) -> JsonEntry:
    # Per sub-key fallback, so one bad field keeps the others.
    obj = dict(DEFAULTS[key])
    for sub, default in DEFAULTS[key].items():
        if sub in stored:
            try:
                obj[sub] = team_rules.check_object(key, {**DEFAULTS[key], sub: stored[sub]})[sub]
            except ValueError:
                obj[sub] = default
    return obj


def stored_keys(path: Path) -> set[str]:
    """Environment-backed settings this project's render.json sets itself (non-empty valid value)."""
    raw = team_rules.migrated(read_json(path))
    if raw.pop("_priority_migrated", False):
        raw.pop("priority", None)
    stored: set[str] = set()
    for key in ENV_BACKED:
        if key not in raw:
            continue
        try:
            value = team_rules.check_value(key, raw[key])
        except ValueError:
            continue
        if value not in _EMPTY:
            stored.add(key)
    return stored


def write_settings(path: Path, patch: object, env_farm: JsonEntry) -> JsonEntry:
    """Validate and merge *patch* into the stored settings. Raises ValueError.

    An environment-backed key is written only if the project already stores it or the patch sets
    it to something other than the studio value, so the project keeps following the environment.
    """
    if not isinstance(patch, dict):
        raise ValueError("settings patch must be an object")
    merged = read_settings(path)
    stored = stored_keys(path)
    clean: JsonEntry = {}
    for key, value in cast("JsonEntry", patch).items():
        if key not in DEFAULTS:
            raise ValueError(f"unknown setting: {key}")
        if key in OBJECT_KEYS and isinstance(value, dict):
            value = {**merged[key], **cast("JsonEntry", value)}  # partial patch: keep the sub-keys it does not name
        clean[key] = team_rules.check_value(key, value)
    merged.update(clean)
    merged["schema_version"] = SCHEMA_VERSION

    out = copy.deepcopy(merged)
    for key in ENV_BACKED:
        if key in stored:
            continue
        if key not in clean or clean[key] in _EMPTY or clean[key] == env_farm.get(key):
            out.pop(key, None)  # not the project's own choice
            merged[key] = copy.deepcopy(DEFAULTS[key])
    if not write_json(path, out):
        raise ValueError("could not write render settings")
    return merged


def effective_settings(path: Path, project_name: str, env_farm: JsonEntry, machine_engine: str = "") -> JsonEntry:
    """Settings the render code uses: render.json > studio environment > empty.

    Adds the environment-only values (blade_tractor_python, render_tag, default_share, denoise_tag,
    room_pattern, forbid_drive_letters) and value_sources {key: "project" | "studio" | ""}.
    *machine_engine* is the engine the Tractor client set on this machine (TRACTOR_ENGINE).
    """
    settings = read_settings(path)
    stored = stored_keys(path)
    sources: dict[str, str] = {}
    for key in ENV_BACKED:
        if key in stored:
            sources[key] = "project"
        elif env_farm.get(key) not in ("", [], None, DEFAULTS[key]):
            settings[key] = copy.deepcopy(env_farm[key])
            sources[key] = "studio"
        else:
            sources[key] = ""
    for key in ENV_ONLY:
        settings[key] = env_farm[key]

    settings["tractor_project"] = settings["tractor_project"] or project_name
    settings["bridge_script"] = settings["bridge_script"] or str(BUNDLED_BRIDGE)
    settings["engine"] = settings["engine"] or machine_engine.strip()
    settings["husk_path"] = settings["husk_path"] or "husk"  # from the blade PATH
    settings["value_sources"] = sources
    return settings

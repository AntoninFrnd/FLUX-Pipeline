# studio_config.py - the studio's own settings: FLUX_ROOT/config/studio.json.
#
# A workspace (FLUX_ROOT) is one studio. studio.json holds what belongs to that studio and
# not to FLUX, so nothing of a given school or studio is written in the code:
#   * environment         link to the studio's environment file (farm engine, blade paths,
#                         tags...), FLUX_ROOT-relative or absolute (UNC). Changing the link
#                         switches the whole environment at once. Empty = no environment.
#   * legacy_supervisors  supervisors of the projects created before roles existed (no
#                         roles.json).
# FLUX ships it empty. Keys are stable: only add new ones.

from __future__ import annotations

import copy
from contextlib import suppress
from pathlib import Path
from typing import Any, cast

from flux_runtime.json_files import read_json, read_json_for_update, write_json

from core import paths
from core.constants import JSON_STUDIO

SCHEMA_VERSION = 1

DEFAULTS: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "environment": "",
    "legacy_supervisors": [],
}


def studio_path() -> Path:
    """FLUX_ROOT/config/studio.json. Raises RuntimeError without a FLUX_ROOT."""
    return paths.get_config_dir() / JSON_STUDIO


def _check_names(value: object) -> list[str]:
    from utils.user_utils import is_valid_user_name  # noqa: PLC0415 - import cycle

    message = "legacy_supervisors doit etre une liste de noms d'artistes"
    if not isinstance(value, list):
        raise ValueError(message)
    raw_names = cast("list[object]", value)
    if not all(isinstance(raw, str) for raw in raw_names):
        raise ValueError(message)

    names: list[str] = []
    for raw in cast("list[str]", raw_names):
        name = raw.strip().upper()
        if not is_valid_user_name(name):
            raise ValueError(f"Nom d'artiste invalide : {raw!r}")
        if name not in names:
            names.append(name)
    return names


def _check_value(key: str, value: object) -> str | list[str]:
    if key == "environment":
        if not isinstance(value, str):
            raise ValueError("environment doit etre un chemin (texte)")
        return value.strip()
    if key == "legacy_supervisors":
        return _check_names(value)
    raise ValueError(f"Reglage du studio inconnu : {key}")


def read_studio(path: Path | None = None) -> dict[str, Any]:
    """Stored settings merged over DEFAULTS. Never raises (no FLUX_ROOT = defaults)."""
    settings = copy.deepcopy(DEFAULTS)
    try:
        raw = read_json(path or studio_path())
    except RuntimeError:
        return settings
    if not isinstance(raw, dict):
        return settings
    for key in ("environment", "legacy_supervisors"):
        if key in raw:
            # a value that does not pass the check keeps the default
            with suppress(ValueError):
                settings[key] = _check_value(key, raw[key])
    return settings


def write_studio(patch: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    """Validate and merge *patch* into studio.json. Raises ValueError."""
    if not isinstance(patch, dict):
        raise ValueError("Reglages du studio : objet attendu")
    target = path or studio_path()
    try:
        read_json_for_update(target)  # refused: the defaults would erase the stored settings
    except OSError as exc:
        raise ValueError(f"Reglages du studio illisibles, rien n'est change : {target}") from exc
    merged = read_studio(target)
    for key, value in patch.items():
        if key == "schema_version":
            continue
        merged[key] = _check_value(key, value)
    merged["schema_version"] = SCHEMA_VERSION
    if not write_json(target, merged):
        raise ValueError(f"Ecriture impossible : {target}")
    return merged


def resolve_link(link: str) -> Path | None:
    """The file a studio link points to: absolute as is, relative to FLUX_ROOT. None if empty."""
    link = (link or "").strip()
    if not link:
        return None
    target = Path(link)
    if target.is_absolute() or link.startswith(("\\\\", "//")):
        return target
    root = paths.get_flux_root()
    return (Path(root) / target) if root else None


def environment_path(studio: dict[str, Any] | None = None) -> Path | None:
    """The environment file the studio links to, None when there is none."""
    return resolve_link((studio or read_studio())["environment"])


def legacy_supervisors(studio: dict[str, Any] | None = None) -> list[str]:
    """Supervisors of the projects created before roles existed."""
    return list((studio or read_studio())["legacy_supervisors"])

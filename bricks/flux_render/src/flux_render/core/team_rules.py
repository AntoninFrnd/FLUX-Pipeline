"""Per-project render (Tractor) team settings: keys, defaults and checks of render.json (pure).

Keys are stable (ADR 0004): never rename them, only add new ones.
"""

from __future__ import annotations

import re
from typing import cast

from flux_runtime.json_files import JsonEntry

from flux_render.core import farm_targets
from flux_render.core.studio_env import RENDERERS

# 2 (2026-10-23): default priority 100 -> 1. A v1 file holding 100 had the old default, not a choice.
SCHEMA_VERSION = 2
OLD_DEFAULT_PRIORITY = 100
# Tractor: a higher number goes first (tq chpri help). Every job starts at 1: same as everyone.
DEFAULT_PRIORITY = 1

DEFAULTS: JsonEntry = {
    "schema_version": SCHEMA_VERSION,
    "tractor_project": "",  # empty => FLUX project name (see effective_settings)
    "priority": DEFAULT_PRIORITY,  # 1..10000
    "maxactive": 0,  # 0 = no cap
    "chunk_size": 5,
    # Per render chunk (2026-10-23): killed past this many minutes (Tractor -maxrunsecs), 0 = no bound;
    # ready again when husk exits with one of these codes (-retryrc), [] = never.
    "max_task_minutes": 0,
    "retry_exit_codes": [],
    "renderer": "",  # "" = choose at launch (studio environment may set one)
    "freeze_by_default": True,
    # Scheduled job ("Lancer a"): freeze when the render starts (on the blade) or at submit (2026-10-23).
    "freeze_when": "start",
    # Houdini on the blades: its embedded python + pxr freeze at start (no Houdini license).
    # Empty = the studio environment value; still empty => freeze at start is refused (require_houdini).
    "houdini_path": "",
    # RenderMan denoise after the render: denoise_batch on the blades, crossframe by default.
    # Empty = the studio environment value; still empty => denoise is refused (require_denoise).
    "denoise_path": "",
    "denoise_crossframe": True,
    # Night window off by default (2026-10-22): opt-in in the advanced settings.
    "schedule": {"enabled": False, "start": "18:00", "end": "08:00", "kill_at_end": False},
    "service_karma": "",
    "service_renderman": "",
    "envkeys": [],
    "husk_path": "",  # empty => environment, then "husk" from the blade PATH
    "bridge_python": "",  # Tractor's Python 2.7
    "bridge_script": "",
    "engine": "",  # host:port, empty => TRACTOR_ENGINE of the machine
    "engine_user": "",  # engine login, empty => environment, then the FLUX user name
    # Network folder of the engine's limits.config (UNC). Only the locked farm screen writes there.
    "engine_config_dir": "",
    # Real farm by default (validated by an echo job, 2026-10-23); simulation stays opt-in.
    "dry_run": False,
    # Farm throttling (2026-10-23). percent 0 = off; "of" = alive blades or blades free right now.
    "job_share": {"percent": 0, "of": "alive"},  # default per-job share, overridable at submit
    # Kept for old render.json files, never applied since 2026-10-23 (the engine's Shares decide).
    "team_cap": {"percent": 0, "of": "alive"},
    "host_groups": {},  # team machine groups {"name": ["PC01", ...]}
    "exclude_hosts": [],  # never render on these machines
}
OBJECT_KEYS = ("schedule", "job_share", "team_cap")
# Settings the studio environment can provide: stored in render.json = the project's own choice,
# otherwise the environment value (precedence: render.json > studio environment > empty).
ENV_BACKED = ("renderer", "priority", "houdini_path", "denoise_path", "husk_path", "bridge_python", "engine",
              "engine_user", "engine_config_dir", "service_karma", "service_renderman", "envkeys")  # fmt: skip
# Environment values the render code reads but render.json never stores.
ENV_ONLY = ("blade_tractor_python", "render_tag", "default_share", "denoise_tag", "room_pattern",
            "forbid_drive_letters")  # fmt: skip
FREEZE_WHEN = ("start", "submit")

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_STR_KEYS = ("tractor_project", "service_karma", "service_renderman", "husk_path", "bridge_python", "bridge_script",
             "engine", "engine_user", "engine_config_dir")  # fmt: skip
_BOOL_KEYS = ("freeze_by_default", "dry_run", "denoise_crossframe")
# key -> (minimum, message) of the integer settings.
_INT_KEYS = {
    "maxactive": (0, "maxactive must be an integer >= 0 (0 = no cap)"),
    "max_task_minutes": (0, "max_task_minutes must be an integer >= 0 (0 = no bound)"),
    "chunk_size": (1, "chunk_size must be an integer >= 1"),
}


def is_int(value: object) -> bool:
    """True for an int that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def check_value(key: str, value: object) -> object:
    """The normalized value of one setting. Raises ValueError with a readable message."""
    if key == "schema_version":
        if value != SCHEMA_VERSION:
            raise ValueError(f"schema_version must be {SCHEMA_VERSION}")
        return SCHEMA_VERSION
    if key == "priority":
        if not is_int(value) or not 1 <= cast("int", value) <= 10000:
            raise ValueError("priority must be an integer between 1 and 10000")
        return value
    if key in _INT_KEYS:
        minimum, message = _INT_KEYS[key]
        if not is_int(value) or cast("int", value) < minimum:
            raise ValueError(message)
        return value
    if key == "retry_exit_codes":
        codes = cast("list[object]", value) if isinstance(value, list) else None
        message = "retry_exit_codes must be a list of non-zero integers (0 = success)"
        if codes is None:
            raise ValueError(message)

        for code in codes:
            if not is_int(code) or code == 0:
                raise ValueError(message)
        return sorted({cast("int", code) for code in codes})
    if key in _BOOL_KEYS:
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false")
        return value
    if key in OBJECT_KEYS:
        return check_object(key, value)
    return _check_other(key, value)


def _check_other(key: str, value: object) -> object:
    if key == "renderer":
        if value != "" and value not in RENDERERS:
            raise ValueError(f"renderer must be empty or one of: {', '.join(RENDERERS)}")
        return value
    if key == "freeze_when":
        if value not in FREEZE_WHEN:
            raise ValueError(f"freeze_when must be one of: {', '.join(FREEZE_WHEN)}")
        return value
    if key == "houdini_path":
        if not isinstance(value, str):
            raise ValueError("houdini_path must be the Houdini install folder of the blades (or empty)")
        return value.strip().replace("\\", "/").rstrip("/")
    if key == "denoise_path":
        if not isinstance(value, str):
            raise ValueError("denoise_path must be denoise_batch.exe on the blades (or empty)")
        return value.strip().replace("\\", "/")
    if key == "exclude_hosts":
        try:
            return _check_hosts(key, value)
        except ValueError as exc:
            raise ValueError(f"exclude_hosts: {exc}") from None
    if key == "host_groups":
        return _check_host_groups(value)
    if key == "envkeys":
        items = cast("list[object]", value) if isinstance(value, list) else None
        if items is None or not all(isinstance(item, str) for item in items):
            raise ValueError("envkeys must be a list of strings")
        return list(items)
    if key in _STR_KEYS:
        if not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
        return value.strip()
    raise ValueError(f"unknown setting: {key}")


def check_object(key: str, value: object) -> JsonEntry:
    """The schedule or a share object, merged over its defaults. Raises ValueError."""
    if not isinstance(value, dict):
        raise ValueError(f"{key} must be an object")
    given = cast("JsonEntry", value)
    unknown = sorted(set(given) - set(DEFAULTS[key]))
    if unknown:
        raise ValueError(f"unknown {key} key: {', '.join(unknown)}")
    out: JsonEntry = {**DEFAULTS[key], **given}
    if key == "schedule":
        _check_schedule(out)
    else:
        if not is_int(out["percent"]) or not 0 <= out["percent"] <= 100:
            raise ValueError(f"{key}.percent must be an integer between 0 and 100")
        if out["of"] not in farm_targets.SHARE_BASES:
            raise ValueError(f"{key}.of must be one of: {', '.join(farm_targets.SHARE_BASES)}")
    return out


def _check_schedule(schedule: JsonEntry) -> None:
    for key in ("enabled", "kill_at_end"):
        if not isinstance(schedule[key], bool):
            raise ValueError(f"schedule.{key} must be true or false")
    for key in ("start", "end"):
        if not isinstance(schedule[key], str) or not _HHMM.match(schedule[key]):
            raise ValueError(f"schedule.{key} must be HH:MM (00:00 to 23:59)")


def _check_hosts(key: str, value: object) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list of machine names")
    names: list[str] = []
    for host in cast("list[object]", value):
        names.append(str(host).strip())
    return sorted({farm_targets.check_host(name) for name in names if name})


def _check_host_groups(value: object) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        raise ValueError("host_groups must be an object {name: [machines]}")
    groups: dict[str, list[str]] = {}
    for raw_name, hosts in cast("JsonEntry", value).items():
        name = str(raw_name).strip()
        if not name or not farm_targets.check_host(name):
            raise ValueError(f"host_groups: invalid group name '{name}'")
        groups[name] = _check_hosts(f"host_groups.{name}", hosts)
    return dict(sorted(groups.items()))


def migrated(raw: object) -> JsonEntry:
    """render.json as stored, with the old default priority of a v1 file dropped (it was not a choice)."""
    if not isinstance(raw, dict):
        return {}
    entry = cast("JsonEntry", raw)
    if entry.get("schema_version", 1) < 2 and entry.get("priority") == OLD_DEFAULT_PRIORITY:
        entry = {key: value for key, value in entry.items() if key != "priority"}
        entry["priority"] = DEFAULT_PRIORITY
        entry["_priority_migrated"] = True
    return entry


def require_houdini(settings: JsonEntry) -> str:
    """Houdini folder of the blades, needed by freeze at start. Raises ValueError (French, names the setting)."""
    if not settings.get("houdini_path"):
        raise ValueError(
            "Gel au demarrage impossible : le dossier Houdini des blades (reglage houdini_path) "
            "n'est pas renseigne. Le renseigner dans Avance ou dans l'environnement du studio."
        )
    if not settings.get("blade_tractor_python"):
        raise ValueError(
            "Gel au demarrage impossible : le Python de Tractor sur les blades "
            "(reglage blade_tractor_python) n'est pas renseigne dans l'environnement du studio."
        )
    return settings["houdini_path"]


def require_denoise(settings: JsonEntry) -> str:
    """denoise_batch of the blades. Raises ValueError (French, names the setting)."""
    if not settings.get("denoise_path"):
        raise ValueError(
            "Denoise impossible : le chemin de denoise_batch sur les blades (reglage denoise_path) "
            "n'est pas renseigne. Le renseigner dans Avance ou dans l'environnement du studio."
        )
    return settings["denoise_path"]


def priority_warning(settings: JsonEntry) -> str | None:
    """Short warning when priority is above the default (it impacts other teams)."""
    priority = settings.get("priority", DEFAULT_PRIORITY)
    if is_int(priority) and priority > DEFAULT_PRIORITY:
        return (
            f"Priorite {priority} au-dessus de la priorite par defaut ({DEFAULT_PRIORITY}) : "
            "vos jobs passent avant ceux des autres equipes."
        )
    return None

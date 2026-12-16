"""The switches of one machine: the env var each one sets, the values it takes, the text written to the env.

The pipe's code reads these env vars (publish conform .tx, USD proxy, portable paths, copy caps, Flows hooks and
scheduler, Houdini autosave and backup cleaner). A value saved on the settings page goes to the env through
`env_text`, after `check_value` refused anything out of range.
"""

from __future__ import annotations

from typing import NamedTuple, cast

from flux_settings.core.errors import SettingError

# A value a switch accepts once checked.
SwitchValue = bool | int | float


class Switch(NamedTuple):
    """One switch: the env var it sets and the kind of value it takes."""

    env: str
    kind: str  # bool, count, minutes, days, mbps or reduction


SWITCHES: dict[str, Switch] = {
    "conform_tx": Switch("FLUX_CONFORM_TX", "bool"),
    "conform_tx_colorconvert": Switch("FLUX_CONFORM_TX_COLORCONVERT", "bool"),
    "proxy_usd": Switch("FLUX_PROXY_USD", "bool"),
    "proxy_reduction": Switch("FLUX_PROXY_REDUCTION", "reduction"),
    "portable_paths": Switch("FLUX_PORTABLE_PATHS", "bool"),
    # Publish copy caps of this machine.
    "publish_max_parallel": Switch("FLUX_PUBLISH_MAX_PARALLEL", "count"),
    "publish_max_mbps": Switch("FLUX_PUBLISH_MAX_MBPS", "mbps"),
    # Flows: event.on_publish emission (read at each publish) and the background scheduler (read at start).
    "flows_hooks": Switch("FLUX_FLOWS_HOOKS", "bool"),
    "flows_scheduler": Switch("FLUX_FLOWS_SCHEDULER", "bool"),
    # Houdini autosave interval in minutes, 0 = off (ADR 0090 point 6).
    "houdini_autosave_minutes": Switch("FLUX_HOUDINI_AUTOSAVE_MINUTES", "minutes"),
    # Age in days past which the Houdini backups go, 0 = cleaner off (ADR 0092).
    "houdini_backup_keep_days": Switch("FLUX_HOUDINI_BACKUP_KEEP_DAYS", "days"),
}

# Integer kinds: lowest, highest, what the message says is expected.
_INTEGER_RANGES: dict[str, tuple[int, int, str]] = {
    "count": (1, 64, "entier entre 1 et 64 attendu"),
    "minutes": (0, 120, "entier entre 0 (desactive) et 120 minutes attendu"),
    "days": (0, 365, "entier entre 0 (desactive) et 365 jours attendu"),
}


def check_value(name: str, value: object) -> SwitchValue | None:
    """The value of switch *name* as the env will get it; None means back to the default.

    Raises SettingError for an unknown switch or a value of the wrong type or out of range.
    """
    if name not in SWITCHES:
        raise SettingError(f"reglage inconnu : {name}")
    if value is None:
        return None

    kind = SWITCHES[name].kind
    if kind == "bool":
        if not isinstance(value, bool):
            raise SettingError(f"{name} : vrai ou faux attendu")
        return value

    # bool is an int for Python: refused for every number switch.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SettingError(f"{name} : nombre attendu")

    if kind in _INTEGER_RANGES:
        lowest, highest, expected = _INTEGER_RANGES[kind]
        if int(value) != value or not lowest <= value <= highest:
            raise SettingError(f"{name} : {expected}")
        return int(value)

    if kind == "mbps":
        if not 0.0 <= value <= 10000.0:
            raise SettingError(f"{name} : debit entre 0 (desactive) et 10000 Mo/s attendu")
        return float(value)

    if not 0.0 < value < 1.0:
        raise SettingError(f"{name} : nombre entre 0 et 1 (exclus) attendu")
    return float(value)


def env_text(kind: str, value: SwitchValue) -> str:
    """The env var text of a checked *value* of *kind*."""
    if kind == "bool":
        return "1" if value else "0"
    if kind in _INTEGER_RANGES:
        return str(int(value))
    return repr(float(value))


def known_switches(saved: object) -> dict[str, object]:
    """The saved values of known switches; an unknown name or a prefs entry that is not an object is ignored."""
    if not isinstance(saved, dict):
        return {}
    values = cast("dict[str, object]", saved)
    return {name: value for name, value in values.items() if name in SWITCHES}

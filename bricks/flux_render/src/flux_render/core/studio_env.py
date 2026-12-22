"""The studio's farm environment (ADR 0063): its keys, neutral defaults and checks (pure).

CONFIG/studio.json "environment" links to a JSON file holding everything the render code must know about THIS
studio's farm (engine, blade paths, tags, room naming...). FLUX ships with nothing: every value is empty or neutral,
so no school or studio is written in the code.

    {"schema_version": 1, "name": "", "farm": {...see FARM_DEFAULTS...}}

Precedence of a render setting: value stored in the project's render.json > this environment > empty.
Keys are stable (ADR 0004): only add new ones.
"""

from __future__ import annotations

import copy
import re
from contextlib import suppress
from typing import cast

from flux_runtime.json_files import JsonEntry

SCHEMA_VERSION = 1
# Tractor's implicit limit tag of a husk command is the application name; "default" is the Share
# name FLUX has always read for projects the engine does not list (observed on a real engine).
NEUTRAL_RENDER_TAG = "husk"
NEUTRAL_DEFAULT_SHARE = "default"
RENDERERS = ("karma", "renderman")

FARM_DEFAULTS: JsonEntry = {
    "engine": "",  # host:port of the Tractor engine (empty => TRACTOR_ENGINE of the machine)
    "engine_user": "",  # engine login (empty => the FLUX user name, see tractor_bridge)
    "engine_config_dir": "",  # folder of the engine's limits.config (UNC)
    "bridge_python": "",  # Tractor's Python 2.7 on the workstations (runs the bridge)
    "blade_tractor_python": "",  # the same Python as seen from the blades (runs the freeze-at-start script)
    "houdini_path": "",  # Houdini install folder on the blades
    "denoise_path": "",  # denoise_batch on the blades
    "husk_path": "",  # husk on the blades (empty => "husk" from the blade PATH)
    "renderer": "",  # "" = choose at launch, or karma | renderman
    "priority": 1,  # default job priority (Tractor: higher goes first)
    "render_tag": NEUTRAL_RENDER_TAG,
    "default_share": NEUTRAL_DEFAULT_SHARE,
    "denoise_tag": "",  # limit tag added to denoise commands ("" = no -tags)
    "room_pattern": "",  # regex with groups: blade name -> room ("" = no room grouping)
    "forbid_drive_letters": False,
    "service_karma": "",
    "service_renderman": "",
    "envkeys": [],
}
DEFAULTS: JsonEntry = {"schema_version": SCHEMA_VERSION, "name": "", "farm": FARM_DEFAULTS}

_ENGINE = re.compile(r"^[A-Za-z0-9_.-]+(:\d{1,5})?$")
_USER = re.compile(r"^[A-Za-z0-9_.@\\-]{1,64}$")
_TAG = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_TAG_KEYS = ("render_tag", "default_share", "denoise_tag")
_SLASH_KEYS = ("blade_tractor_python", "houdini_path", "denoise_path", "husk_path")  # written in job scripts
_LABELS = {
    "engine": "Moteur Tractor", "engine_user": "Compte du moteur", "engine_config_dir": "Dossier de config du moteur",
    "bridge_python": "Python de Tractor (postes)", "blade_tractor_python": "Python de Tractor (blades)",
    "houdini_path": "Dossier Houdini des blades", "denoise_path": "denoise_batch des blades",
    "husk_path": "husk des blades", "renderer": "Moteur de rendu par defaut", "priority": "Priorite par defaut",
    "render_tag": "Tag de limite des rendus", "default_share": "Part par defaut",
    "denoise_tag": "Tag de limite du denoise", "room_pattern": "Motif des salles",
    "forbid_drive_letters": "Refuser les lettres de lecteur", "service_karma": "Service Karma",
    "service_renderman": "Service RenderMan", "envkeys": "Cles d'environnement",
}  # fmt: skip


class StudioEnvError(ValueError):
    """Readable French message: nothing was written."""


def check_room_pattern(pattern: str) -> re.Pattern[str]:
    """Compile a room pattern: it needs at least one group (the room name is built from the groups)."""
    if len(pattern) > 200:
        raise StudioEnvError(f"{_LABELS['room_pattern']} : 200 caracteres au plus")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise StudioEnvError(f"{_LABELS['room_pattern']} : expression invalide ({exc})") from None
    if regex.groups < 1:
        raise StudioEnvError(
            f"{_LABELS['room_pattern']} : au moins un groupe entre parentheses est attendu, "
            "par exemple ^([A-Za-z]+)(\\d{2})"
        )
    return regex


def room_of(name: str, pattern: str) -> str | None:
    """Room of a blade from the studio pattern: the groups joined, upper case. None = no room."""
    if not pattern:
        return None
    try:
        match = check_room_pattern(pattern).match(name or "")
    except StudioEnvError:
        return None
    if not match:
        return None
    room = "".join(group for group in match.groups() if group)
    return room.upper() or None


def check_value(key: str, value: object) -> object:
    """The normalized value of one farm key. Raises StudioEnvError with the setting's French label."""
    label = _LABELS.get(key, key)
    if key == "priority":
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 10000:
            raise StudioEnvError(f"{label} : nombre entier entre 1 et 10000")
        return value
    if key == "forbid_drive_letters":
        if not isinstance(value, bool):
            raise StudioEnvError(f"{label} : oui ou non")
        return value
    if key == "envkeys":
        items = cast("list[object]", value) if isinstance(value, list) else None
        if items is None or not all(isinstance(item, str) for item in items):
            raise StudioEnvError(f"{label} : liste de textes")
        texts: list[str] = []
        for item in items:
            text = str(item).strip()
            if text:
                texts.append(text)
        return texts
    if not isinstance(value, str):
        raise StudioEnvError(f"{label} : texte attendu")
    return _check_text(key, label, value.strip())


def _check_text(key: str, label: str, value: str) -> str:
    if "\n" in value or "\r" in value or "\0" in value:
        raise StudioEnvError(f"{label} : une seule ligne attendue")
    if not value:
        return ""
    if key == "engine" and not _ENGINE.match(value):
        raise StudioEnvError(f"{label} : forme attendue hote ou hote:port")
    if key == "engine_user" and not _USER.match(value):
        raise StudioEnvError(f"{label} : lettres, chiffres et _ . @ - seulement (64 au plus)")
    if key == "renderer" and value not in RENDERERS:
        raise StudioEnvError(f"{label} : vide, karma ou renderman")
    if key in _TAG_KEYS and not _TAG.match(value):
        raise StudioEnvError(f"{label} : lettres, chiffres et _ . - seulement (64 au plus)")
    if key == "room_pattern":
        check_room_pattern(value)
    if key in _SLASH_KEYS:
        value = value.replace("\\", "/")
        return value.rstrip("/") if key == "houdini_path" else value
    return value  # bridge_python, engine_config_dir, service_*: kept as typed


def check_farm(farm: object) -> JsonEntry:
    """Validated copy of *farm* (known keys only). Raises StudioEnvError."""
    if not isinstance(farm, dict):
        raise StudioEnvError("Environnement : objet 'farm' attendu")
    known = cast("JsonEntry", farm)
    unknown = sorted(set(known) - set(FARM_DEFAULTS))
    if unknown:
        raise StudioEnvError(f"Reglage d'environnement inconnu : {', '.join(unknown)}")
    return {key: check_value(key, value) for key, value in known.items()}


def merge(raw: object) -> JsonEntry:
    """The environment read from *raw*: neutral defaults, then each valid known value (a bad one reads as neutral)."""
    out = copy.deepcopy(DEFAULTS)
    if not isinstance(raw, dict):
        return out
    entry = cast("JsonEntry", raw)
    if isinstance(entry.get("name"), str):
        out["name"] = entry["name"].strip()
    farm = entry.get("farm")
    for key, value in cast("JsonEntry", farm).items() if isinstance(farm, dict) else ():
        if key in FARM_DEFAULTS:
            with suppress(StudioEnvError):  # a bad value reads as the neutral default
                out["farm"][key] = check_value(key, value)
    for key, default in (("render_tag", NEUTRAL_RENDER_TAG), ("default_share", NEUTRAL_DEFAULT_SHARE)):
        out["farm"][key] = out["farm"][key] or default
    return out

"""The channels and groups an artist muted (P5): personal, never in the shared journal.

Each workstation writes its own file, `<users>/<artist>/team_mutes.json` = {project: {"channels": [keys], "groups":
[rids]}} (one file per author, ADR 0062). A muted channel no longer rings for "Prevenir l'equipe" and shows no unread
count; an @mention still notifies.
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any, cast

MUTES_FILE_NAME = "team_mutes.json"
MAX_MUTED = 200
_KEYS = ("channels", "groups")


def read_mutes(users_dir: Path, user: str, project: str) -> dict[str, list[str]]:
    """{channels, groups} *user* muted on *project*; empty lists when nothing is muted or the file is unreadable."""
    entry: object = _read_document(users_dir, user).get(project)
    if not isinstance(entry, dict):
        return {key: [] for key in _KEYS}

    stored = cast("dict[str, object]", entry)
    muted: dict[str, list[str]] = {}
    for key in _KEYS:
        muted[key] = _names(stored.get(key))[:MAX_MUTED]
    return muted


def write_mutes(
    users_dir: Path, user: str, project: str, channels: list[str], groups: list[str]
) -> dict[str, list[str]]:
    """Replace what *user* muted on *project*; FileNotFoundError when the artist has no folder."""
    folder = users_dir / user
    if not user or not folder.is_dir():
        raise FileNotFoundError("artiste inconnu : choisis ton nom dans Parametres > User")

    document = _read_document(users_dir, user)
    entry = {"channels": sorted(set(channels))[:MAX_MUTED], "groups": sorted(set(groups))[:MAX_MUTED]}
    if entry["channels"] or entry["groups"]:
        document[project] = entry
    else:
        document.pop(project, None)

    path = folder / MUTES_FILE_NAME
    temporary = path.with_name(f".flux_tmp_{secrets.token_hex(4)}.json")
    temporary.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)
    return entry


def _read_document(users_dir: Path, user: str) -> dict[str, Any]:
    try:
        document: object = json.loads((users_dir / user / MUTES_FILE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast("dict[str, Any]", document) if isinstance(document, dict) else {}


def _names(values: object) -> list[str]:
    # A hand-edited file may hold anything: only the strings of a list count.
    if not isinstance(values, list):
        return []
    return [value for value in cast("list[object]", values) if isinstance(value, str)]

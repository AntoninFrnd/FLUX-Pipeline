"""Notify settings rules, per project and per person, and the masking of the relay secret. Pure, no I/O.

Project (collab.json "notify"): {"discord_webhook", "digest_minutes", "include_project", "include_text",
"discord_bot"}, edited by a lead or supervisor only. Person (User.json "notify"): {"channel": none | discord,
"discord_id", "discord_linked_at", "discord_name", "muted": [event types this person does not want, ADR 0091]};
an old "ntfy" channel reads as "none". The webhook sits in the shared folder (readable by the team, regenerable):
it leaves the backend masked only.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, cast

from flux_runtime.json_files import JsonEntry

from flux_notify.core.events import EVENT_TYPES
from flux_notify.core.json_shapes import entries, entry

COLLAB_FILE = "collab.json"
SCHEMA_VERSION = 1
CHANNELS = ("none", "discord")
DIGEST_MIN, DIGEST_MAX = 1, 120
DEFAULT_DIGEST_MINUTES = 5
MASK = "****"
BOT_FIELDS = ("app_id", "name", "host")

# discord_webhook: fallback while the bot is offline; include_text: False keeps the message text out of Discord;
# discord_bot: {"app_id", "name", "host"}, public: the token never leaves the PC that hosts the bot.
PROJECT_DEFAULTS: JsonEntry = {
    "discord_webhook": "",
    "digest_minutes": DEFAULT_DIGEST_MINUTES,
    "include_project": False,
    "include_text": True,
    "discord_bot": {},
}
USER_DEFAULTS: JsonEntry = {"channel": "none", "discord_id": "", "discord_linked_at": "", "discord_name": ""}


# ── project ───────────────────────────────────────────────────────────────────


def project_settings(collab: object) -> JsonEntry:
    """The project settings read from the collab.json document, defaults filled and values cleaned."""
    stored = entry(entry(collab).get("notify"))
    settings = dict(PROJECT_DEFAULTS)
    settings.update({key: stored[key] for key in PROJECT_DEFAULTS if key in stored})
    settings["digest_minutes"] = clamp_minutes(settings.get("digest_minutes"))
    settings["include_project"] = bool(settings.get("include_project"))
    settings["include_text"] = bool(settings.get("include_text"))
    settings["discord_bot"] = bot_info(settings.get("discord_bot"))
    return settings


def merge_project_patch(settings: JsonEntry, patch: Mapping[str, Any]) -> JsonEntry:
    """*settings* with *patch* applied; a masked webhook keeps the stored one. Raises ValueError on a bad webhook."""
    merged = dict(settings)
    for key in PROJECT_DEFAULTS:
        if patch.get(key) is None or key == "discord_bot":
            continue  # discord_bot: set_bot only
        value = patch[key]
        if key == "discord_webhook":
            if is_masked(value):
                continue
            value = str(value).strip()
            if value and not value.startswith("https://"):
                raise ValueError("Le webhook Discord doit commencer par https://")
        elif key == "digest_minutes":
            value = clamp_minutes(value)
        elif key in ("include_project", "include_text"):
            value = bool(value)
        merged[key] = value
    return merged


def bot_info(info: object) -> dict[str, str]:
    """The public bot info (app id, name, host PC), {} when there is no bot."""
    values = entry(info)
    if not values.get("app_id"):
        return {}
    return text_fields(values, BOT_FIELDS)


def text_fields(values: Mapping[str, Any], keys: Iterable[str]) -> dict[str, str]:
    """The *keys* of *values* as text, "" for a missing or empty one."""
    fields: dict[str, str] = {}
    for key in keys:
        fields[key] = str(values.get(key) or "")
    return fields


def collab_document(settings: JsonEntry, by: str, at: str) -> JsonEntry:
    """The collab.json document that stores *settings*."""
    return {"schema_version": SCHEMA_VERSION, "notify": settings, "updated_by": by, "updated_at": at}


def public_project(settings: JsonEntry) -> JsonEntry:
    """The project settings as the API shows them: the webhook masked."""
    return {
        **settings,
        "discord_webhook": mask(settings.get("discord_webhook")),
        "has_webhook": bool(settings.get("discord_webhook")),
    }


def clamp_minutes(value: object) -> int:
    """The digest delay kept between DIGEST_MIN and DIGEST_MAX minutes; the default when unreadable."""
    if not isinstance(value, (int, float, str)):
        return DEFAULT_DIGEST_MINUTES
    try:
        minutes = int(value)
    except (ValueError, OverflowError):
        return DEFAULT_DIGEST_MINUTES
    return max(DIGEST_MIN, min(DIGEST_MAX, minutes))


# ── person ────────────────────────────────────────────────────────────────────


def user_prefs(stored: object) -> JsonEntry:
    """A person's prefs from their User.json "notify" value, defaults filled."""
    values = entry(stored)
    prefs = dict(USER_DEFAULTS)
    stored_keys = [key for key in USER_DEFAULTS if key in values]
    prefs.update(text_fields(values, stored_keys))
    if prefs["channel"] not in CHANNELS:
        prefs["channel"] = "none"
    prefs["muted"] = clean_muted(values.get("muted"))
    return prefs


def apply_user_patch(prefs: JsonEntry, patch: Mapping[str, Any]) -> JsonEntry:
    """*prefs* with *patch* applied (channel, Discord id typed by hand, muted types). Raises ValueError."""
    updated = dict(prefs)
    if patch.get("channel") is not None:
        if patch["channel"] not in CHANNELS:
            raise ValueError(f"Canal inconnu : {patch['channel']}")
        updated["channel"] = patch["channel"]
    if patch.get("discord_id") is not None:
        value = str(patch["discord_id"]).strip()
        if value and not value.isdigit():
            raise ValueError("L'identifiant Discord est un nombre (Parametres Discord > Mode developpeur)")
        if value != updated["discord_id"]:
            # Typed by hand: never trusted by the bot.
            updated["discord_linked_at"] = ""
            updated["discord_name"] = ""
        updated["discord_id"] = value
    if patch.get("muted") is not None:
        unknown = [str(kind) for kind in patch["muted"] if kind not in EVENT_TYPES]
        if unknown:
            raise ValueError(f"Type de notification inconnu : {', '.join(unknown)}")
        updated["muted"] = clean_muted(patch["muted"])
    return updated


def clean_muted(value: object) -> list[str]:
    """Known event types only, in EVENT_TYPES order (a typo never mutes anything)."""
    listed = list(cast("Sequence[object]", value)) if isinstance(value, (list, tuple)) else []
    wanted = {str(kind) for kind in listed}
    return [kind for kind in EVENT_TYPES if kind in wanted]


def wants(prefs: JsonEntry, event_type: str) -> bool:
    """False when the person turned this event type off (Parametres > User)."""
    return event_type not in (prefs.get("muted") or [])


def is_linked(prefs: JsonEntry) -> bool:
    """Discord id proven by /link, not typed by hand (anyone could type someone else's)."""
    return bool(prefs.get("discord_id")) and bool(prefs.get("discord_linked_at"))


def has_channel(prefs: JsonEntry, project: JsonEntry) -> bool:
    """True when a notification can reach this person in this project (webhook, or the bot for a linked account)."""
    if prefs.get("channel") != "discord" or not prefs.get("discord_id"):
        return False
    return bool(project.get("discord_webhook")) or (bool(project.get("discord_bot")) and is_linked(prefs))


# ── secrets and link codes ────────────────────────────────────────────────────


def mask(value: object) -> str:
    """'****' + the last 4 characters, '' when unset."""
    text = str(value or "")
    if not text:
        return ""
    return MASK + text[-4:] if len(text) > 8 else MASK


def is_masked(value: object) -> bool:
    """True when the front sent back the masked value (= keep the stored secret)."""
    return str(value or "").startswith(MASK)


def redact(text: str, *values: str | None) -> str:
    """*text* with every secret in *values* replaced by its mask (for log lines)."""
    out = str(text)
    for value in values:
        if value:
            out = out.replace(str(value), mask(value))
    return out


def code_hash(code: str) -> str:
    """The stored form of a /link code: reading the share gives no usable code."""
    return hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()


def fresh_entries(stored: object, now: float, max_age: float) -> list[JsonEntry]:
    """The rows of the JSON array *stored* created less than *max_age* seconds ago."""
    fresh: list[JsonEntry] = []
    for row in entries(stored):
        age = now - float(row.get("created", 0))
        if age < max_age:
            fresh.append(row)
    return fresh

"""Notify settings and the Discord bot's shared files, read and written through the host's ports.

Project settings live in the project's collab.json (lead / supervisor only, rarely written: one document is fine,
like roles.json); a person's prefs in their User.json "notify" (written by its owner only). Plain JSON, so a flow
can read them later (ADR 0062).

Bot files in the setup folder of the share, never a token (ADR 0073, 0082):
    discord_bot_alive.json       {"host", "at"}                      written by the host PC only
    discord_links.json           {"codes": {sha256: {"discord_id", "discord_name", "expires"}}}   host only
    discord_bot_host.lock        flux_runtime.host_lock record, the election of the host
    discord_bot_candidates.json  {host: at}, each PC with the token, refreshed while it waits
    notify_bot/<AUTHOR>.json     [{"id", "discord_id", "text", "created", "components"?}]   one file per author
Link codes are stored hashed: reading the share gives no usable code.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flux_runtime.json_files import JsonEntry, read_json, write_json

from flux_notify.core import settings
from flux_notify.core.json_shapes import entry
from flux_notify.core.ports import People, SetupFiles

BOT_ALIVE_S = 120.0  # the host rewrites its heartbeat every 30 s
CANDIDATE_S = 600.0  # a waiting PC rewrites its line every 5 min
LINK_TTL_S = 600.0
BOT_QUEUE_TTL_S = 86400.0

ALIVE_FILE = "discord_bot_alive.json"
LINKS_FILE = "discord_links.json"
HOST_LOCK_FILE = "discord_bot_host.lock"
CANDIDATES_FILE = "discord_bot_candidates.json"
BOT_QUEUE_DIR = "notify_bot"


class NotifyStore:
    """Project settings, person prefs, Discord links and the bot's shared files."""

    def __init__(self, setup: SetupFiles, people: People) -> None:
        self.setup = setup
        self.people = people

    # ── project ───────────────────────────────────────────────────────────────

    def read_project(self, project: str) -> JsonEntry:
        """The notify settings of *project*, defaults filled."""
        return settings.project_settings(read_json(self._file(project, settings.COLLAB_FILE)))

    def write_project(self, project: str, patch: Mapping[str, Any], by: str) -> JsonEntry:
        """Merge *patch* (a masked webhook = unchanged) and save. Raises ValueError, OSError."""
        merged = settings.merge_project_patch(self.read_project(project), patch)
        return self._write_settings(project, merged, by)

    def set_bot(self, project: str, info: Mapping[str, Any] | None, by: str) -> JsonEntry:
        """Record (or clear with None) the public bot info of *project*: app id, name, host PC."""
        current = self.read_project(project)
        current["discord_bot"] = settings.text_fields(info, settings.BOT_FIELDS) if info else {}
        return self._write_settings(project, current, by)

    def _write_settings(self, project: str, values: JsonEntry, by: str) -> JsonEntry:
        document = settings.collab_document(values, by, _utc_now())
        if not write_json(self._file(project, settings.COLLAB_FILE), document):
            raise OSError(f"Ecriture de {settings.COLLAB_FILE} impossible")
        return values

    # ── person ────────────────────────────────────────────────────────────────

    def read_user(self, name: str) -> JsonEntry:
        """The notify prefs of *name*, defaults filled."""
        return settings.user_prefs(self.people.read(name).get("notify"))

    def write_user(self, name: str, patch: Mapping[str, Any]) -> JsonEntry:
        """Apply *patch* to the prefs of *name* and save. Raises ValueError, OSError."""
        prefs = settings.apply_user_patch(self.read_user(name), patch)
        self._store_prefs(name, prefs)
        return prefs

    def link_discord(self, project: str, name: str, code: str, now: float) -> JsonEntry:
        """A /link code proves the Discord id of *name* (their own FLUX). Returns the new prefs. Raises ValueError."""
        entry = self._codes(project).get(settings.code_hash(code))
        if not isinstance(entry, dict) or float(entry.get("expires", 0)) <= now:
            raise ValueError("Code inconnu ou expire : retape /link dans Discord")
        discord_id = str(entry.get("discord_id") or "")
        for other, other_id in self.list_linked():
            if other_id == discord_id and other.upper() != name.upper():
                raise ValueError(f"Ce compte Discord est deja lie a {other}")
        prefs = self.read_user(name)
        prefs.update(
            {
                "discord_id": discord_id,
                "channel": "discord",
                "discord_name": str(entry.get("discord_name") or ""),
                "discord_linked_at": _utc_now(),
            }
        )
        self._store_prefs(name, prefs)
        return prefs

    def list_linked(self) -> list[tuple[str, str]]:
        """(FLUX name, Discord id) of every linked account."""
        linked: list[tuple[str, str]] = []
        for name in self.people.names():
            prefs = self.read_user(name)
            if settings.is_linked(prefs):
                linked.append((name, prefs["discord_id"]))
        return linked

    def user_for_discord(self, discord_id: str) -> str | None:
        """The one FLUX account linked to *discord_id*; None when none or ambiguous."""
        names = [name for name, linked_id in self.list_linked() if linked_id == str(discord_id)]
        return names[0] if len(names) == 1 else None

    def _store_prefs(self, name: str, prefs: JsonEntry) -> None:
        user = self.people.read(name)
        user["notify"] = prefs
        if not self.people.write(name, user):
            raise OSError("Ecriture de User.json impossible")

    # ── bot presence and election ─────────────────────────────────────────────

    def write_alive(self, project: str, host: str, now: float) -> bool:
        """The host's heartbeat."""
        return write_json(self._file(project, ALIVE_FILE), {"host": host, "at": now})

    def bot_host_now(self, project: str, now: float) -> str:
        """The PC whose bot answers right now (fresh heartbeat), "" when offline."""
        data = entry(read_json(self._file(project, ALIVE_FILE)))
        try:
            fresh = now - float(data.get("at", 0)) < BOT_ALIVE_S
        except (TypeError, ValueError):
            return ""
        return str(data.get("host") or "?") if fresh else ""

    def bot_alive(self, project: str, now: float) -> bool:
        """True when the bot of *project* answers right now, on any PC."""
        return bool(self.bot_host_now(project, now))

    def bot_host_lock_path(self, project: str) -> Path:
        """The election lock of the bot host."""
        return self._file(project, HOST_LOCK_FILE)

    def write_candidate(self, project: str, host: str, now: float) -> bool:
        """*host* is ready to take over the bot."""
        data = self._candidates(project, now)
        data[host] = now
        return write_json(self._file(project, CANDIDATES_FILE), data)

    def drop_candidate(self, project: str, host: str) -> bool:
        """*host* no longer waits to host the bot."""
        path = self._file(project, CANDIDATES_FILE)
        data = entry(read_json(path))
        if host not in data:
            return True
        data.pop(host)
        return write_json(path, data)

    def bot_candidates(self, project: str, now: float) -> list[str]:
        """PCs ready to host the bot (seen within CANDIDATE_S), sorted."""
        return sorted(self._candidates(project, now))

    def _candidates(self, project: str, now: float) -> dict[str, Any]:
        data = entry(read_json(self._file(project, CANDIDATES_FILE)))
        ready: dict[str, Any] = {}
        for host, seen_at in data.items():
            if isinstance(seen_at, (int, float)) and now - seen_at < CANDIDATE_S:
                ready[host] = seen_at
        return ready

    # ── /link codes ───────────────────────────────────────────────────────────

    def add_link_code(self, project: str, code: str, discord_id: str, now: float, discord_name: str = "") -> bool:
        """Store a fresh /link code (hashed), dropping the expired ones."""
        codes = _unexpired(self._codes(project), now)
        codes[settings.code_hash(code)] = {
            "discord_id": str(discord_id),
            "discord_name": str(discord_name)[:64],
            "expires": now + LINK_TTL_S,
        }
        return write_json(self._file(project, LINKS_FILE), {"codes": codes})

    def drop_link_codes(self, project: str, discord_ids: set[str], now: float) -> None:
        """Host side: remove used (linked) and expired codes, so a code works once."""
        codes = self._codes(project)
        kept: dict[str, JsonEntry] = {}
        for key, code in _unexpired(codes, now).items():
            if code.get("discord_id") not in discord_ids:
                kept[key] = code

        if kept != codes:
            write_json(self._file(project, LINKS_FILE), {"codes": kept})

    def _codes(self, project: str) -> dict[str, JsonEntry]:
        codes = entry(entry(read_json(self._file(project, LINKS_FILE))).get("codes"))
        found = {str(key): entry(value) for key, value in codes.items()}
        return {key: value for key, value in found.items() if value}

    # ── DMs left for the host by the other PCs ────────────────────────────────

    def bot_queue_add(self, project: str, author: str, item: JsonEntry, now: float) -> bool:
        """A PC without the token leaves the DM for the host (its own file only)."""
        path = self._file(project, BOT_QUEUE_DIR) / f"{(author or 'UNKNOWN').upper()}.json"
        items = settings.fresh_entries(read_json(path), now, BOT_QUEUE_TTL_S)
        items.append(item)
        path.parent.mkdir(parents=True, exist_ok=True)
        return write_json(path, items)

    def bot_queue_items(self, project: str, now: float) -> list[JsonEntry]:
        """Every fresh DM left for the host, all authors."""
        folder = self._file(project, BOT_QUEUE_DIR)
        try:
            files = sorted(folder.glob("*.json"))
        except OSError:
            return []
        found: list[JsonEntry] = []
        for path in files:
            fresh = settings.fresh_entries(read_json(path), now, BOT_QUEUE_TTL_S)
            found += [item for item in fresh if item.get("id")]
        return found

    def _file(self, project: str, name: str) -> Path:
        return self.setup.path(project, name)


def _unexpired(codes: dict[str, JsonEntry], now: float) -> dict[str, JsonEntry]:
    """The /link codes still valid at *now*."""
    valid: dict[str, JsonEntry] = {}
    for key, code in codes.items():
        if float(code.get("expires", 0)) > now:
            valid[key] = code
    return valid


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")

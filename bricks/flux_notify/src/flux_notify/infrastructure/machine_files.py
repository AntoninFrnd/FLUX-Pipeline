"""The files notify keeps on this PC only: the send queue, the bot token, the bot sent ids, the local bot lock.

One folder per Windows account (%APPDATA%/FluxPipeline), never the shared folder: one queue per PC, so per author
(ADR 0062 R8), never written by two machines; the token never leaves the PC that hosts the bot (ADR 0073).
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from flux_runtime.files import read_shared_text, retry_refused
from flux_runtime.json_files import JsonEntry
from flux_runtime.logs import get_logger

from flux_notify.core.json_shapes import entry

log = get_logger(__name__)

QUEUE_FILE = "notify_queue.jsonl"
TOKENS_FILE = "discord_bot_tokens.json"
LOCK_FILE = "discord_bot.lock"

# One queue file per process: every reader and writer of this process goes through this lock.
QUEUE_LOCK = threading.RLock()


@dataclass(frozen=True)
class MachineFiles:
    """Where this PC's notify files live."""

    folder: Path

    @property
    def queue(self) -> Path:
        """The local send queue."""
        return self.folder / QUEUE_FILE

    @property
    def tokens(self) -> Path:
        """The DPAPI-encrypted bot tokens."""
        return self.folder / TOKENS_FILE

    @property
    def bot_lock(self) -> Path:
        """The lock of the process that runs this PC's bots."""
        return self.folder / LOCK_FILE

    def sent_ids(self, project: str) -> Path:
        """The ids of the shared DMs this host already sent for *project*."""
        safe_name = ""
        for char in project:
            if char.isalnum() or char in "_-":
                safe_name += char
        return self.folder / f"discord_bot_sent_{safe_name}.json"


def machine_folder(environment: Mapping[str, str]) -> Path:
    """%APPDATA%/FluxPipeline, from *environment* (the home folder's Roaming when APPDATA is unset)."""
    appdata = environment.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "FluxPipeline"


class OutboxFile:
    """The local send queue: one JSON item per line, rewritten atomically."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[JsonEntry]:
        """Every readable item; a torn line is skipped, the rest survives. Empty when the file stays refused."""
        try:
            return self.read()
        except OSError as exc:
            log.warning("notify queue unreadable: %s", exc)
            return []

    def read(self) -> list[JsonEntry]:
        """The items of the queue; OSError when the file stays refused."""
        with QUEUE_LOCK:
            try:
                lines = read_shared_text(self.path).splitlines()
            except FileNotFoundError:
                return []
        items: list[JsonEntry] = []
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            row = entry(item)
            if row.get("recipient"):
                items.append(row)
        return items

    def save(self, items: Sequence[JsonEntry]) -> bool:
        """Rewrite the queue atomically (temp file + replace). False on I/O error."""
        with QUEUE_LOCK:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix(".jsonl.tmp")
                text = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items)
                temporary.write_text(text, encoding="utf-8")
                retry_refused(lambda: os.replace(temporary, self.path))
                return True
            except OSError as exc:
                log.warning("notify queue not written: %s", exc)
                return False

    def add(self, new: Sequence[JsonEntry]) -> bool:
        """Append *new* items. False on I/O error."""
        if not new:
            return True
        with QUEUE_LOCK:
            try:
                waiting = self.read()
            except OSError as exc:
                log.warning("notify queue unreadable, nothing added: %s", exc)
                return False
            return self.save([*waiting, *new])


class SentIds:
    """Ids of the shared DMs already sent by this host (local file, kept *keep_s* seconds)."""

    def __init__(self, path: Path, keep_s: float) -> None:
        self.path = path
        self.keep_s = keep_s
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = {}
        self.ids: dict[str, float] = loaded if isinstance(loaded, dict) else {}

    def save(self, now: float) -> None:
        """Forget old ids and write the rest; an unwritable file only costs a resend."""
        self.ids = {key: at for key, at in self.ids.items() if now - at < self.keep_s}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.ids), encoding="utf-8")
        except OSError:
            log.debug("discord bot sent ids not written: %s", self.path.name)

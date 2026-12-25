"""Read what Maya answers to FLUX: a JSON file with the result and Maya's own log.

A command sent to Maya returns no value, so each export or import writes this file. The log of Maya is copied into the
FLUX console on the way, and its errors tell the artist why nothing came out.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - bricks on sys.path inside Maya
from flux_runtime.logs import get_logger

log = get_logger(__name__)

_ERROR_LEVELS = ("ERROR", "CRITICAL")


@dataclass(frozen=True)
class MayaAnswer:
    """*values* is the whole file, *logs* its log records. Both are empty when Maya wrote nothing readable."""

    values: dict[str, Any] = field(default_factory=dict[str, Any])
    logs: list[dict[str, str]] = field(default_factory=list[dict[str, str]])

    @property
    def errors(self) -> list[str]:
        return [record["msg"] for record in self.logs if record["level"] in _ERROR_LEVELS]

    @property
    def warnings(self) -> list[str]:
        return [record["msg"] for record in self.logs if record["level"] == "WARNING"]

    @property
    def reason(self) -> str:
        """The errors of Maya, ready to end a sentence. Empty when Maya reported none."""
        return f" ({' | '.join(self.errors)})" if self.errors else ""


def read_answer(file: Path) -> MayaAnswer:
    """The answer that Maya wrote in *file*. Its log is copied into the FLUX console."""
    if not file.exists():
        return MayaAnswer()
    try:
        values = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("Could not read the answer of Maya: %s", exc)
        return MayaAnswer()

    logs: list[dict[str, str]] = []
    for record in values.get("logs", []):
        logs.append({"level": str(record.get("level", "INFO")).upper(), "msg": str(record.get("msg", ""))})
    for record in logs:
        _copy_to_console(record["level"], record["msg"])
    return MayaAnswer(values, logs)


def _copy_to_console(level: str, message: str) -> None:
    if level in _ERROR_LEVELS:
        log.error("[Maya] %s", message)
    elif level == "WARNING":
        log.warning("[Maya] %s", message)
    else:
        log.info("[Maya] %s", message)

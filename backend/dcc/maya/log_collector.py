"""What FLUX logs inside Maya while it exports or imports, kept to be sent back to the hub with the answer."""

from __future__ import annotations

import logging
from typing import Any


class LogCollector(logging.Handler):
    """Keeps the FLUX log lines between start() and stop(), as ``{level, msg}``."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.records: list[dict[str, Any]] = []

    def start(self) -> None:
        logging.getLogger("flux").addHandler(self)

    def stop(self) -> None:
        logging.getLogger("flux").removeHandler(self)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - arguments that do not fit the text: the text alone is kept
            message = str(record.msg)
        self.records.append({"level": record.levelname, "msg": message})

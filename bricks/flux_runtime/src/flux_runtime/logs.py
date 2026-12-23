# logs.py — the "flux" logger tree shared by every FLUX module and brick.
#
# One root logger "flux" with three outputs: the console, a daily file in APPDATA/Flux/logs, and an
# in-memory ring buffer that the FLUX UI console reads through GET /logs. Handlers are added on the
# first get_logger call, never at import.

from __future__ import annotations

import io
import logging
import os
import sys
import threading
from collections import deque
from datetime import date
from pathlib import Path
from typing import TypedDict

ROOT_LOGGER_NAME = "flux"
BUFFER_CAPACITY = 800
CONSOLE_FORMAT = "%(levelname)-8s %(name)s — %(message)s"
FILE_FORMAT = "%(asctime)s  %(levelname)-8s  %(name)s — %(message)s"
FILE_TIME_FORMAT = "%H:%M:%S"

# logging.getLevelNamesMapping is Python 3.11+, and DCC-side code runs on 3.10.
LEVEL_BY_NAME = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "WARN": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}

ANSI_RESET = "\033[0m"
ANSI_COLOUR_BY_LEVEL = {
    logging.DEBUG: "\033[90m",
    logging.INFO: "\033[0m",
    logging.WARNING: "\033[33m",
    logging.ERROR: "\033[31m",
    logging.CRITICAL: "\033[1;31m",
}


class BufferedRecord(TypedDict):
    """One log line as the UI console receives it; `id` grows so the UI asks only for new lines."""

    id: int
    ts: float
    levelno: int
    level: str
    logger: str
    msg: str


def get_logger(module_name: str) -> logging.Logger:
    """Return the logger "flux.<module_name>", setting up the "flux" outputs on the first call."""
    _set_up_root_once()
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{module_name}")


def get_recent_logs(after: int = 0, min_level: str | None = None) -> list[BufferedRecord]:
    """Buffered records with an id above `after`, at `min_level` or more (a level name, any case)."""
    threshold = _level_number(min_level)
    records = _BUFFER.snapshot()
    newer: list[BufferedRecord] = []
    for record in records:
        if record["id"] > after and record["levelno"] >= threshold:
            newer.append(record)
    return newer


def clear_logs() -> None:
    """Empty the in-memory buffer; the console and the log files are left alone."""
    _BUFFER.clear()


class _RingBuffer:
    """The last records, numbered, safe to fill from any thread."""

    def __init__(self, capacity: int) -> None:
        self._records: deque[BufferedRecord] = deque(maxlen=capacity)
        self._last_id = 0
        self._lock = threading.Lock()

    def add(self, record: logging.LogRecord, message: str) -> None:
        with self._lock:
            self._last_id += 1
            self._records.append(
                {
                    "id": self._last_id,
                    "ts": record.created,
                    "levelno": record.levelno,
                    "level": record.levelname,
                    "logger": record.name,
                    "msg": message,
                }
            )

    def snapshot(self) -> list[BufferedRecord]:
        with self._lock:
            return list(self._records)

    def clear(self) -> None:
        with self._lock:
            self._records.clear()


_BUFFER = _RingBuffer(BUFFER_CAPACITY)
_ROOT_LOCK = threading.Lock()
_root_ready = False


class _BufferHandler(logging.Handler):
    """Copies every record of the "flux" tree into the ring buffer."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            # Bad %-arguments must not lose the line: keep the raw message.
            message = str(record.msg)
        _BUFFER.add(record, message)


class _ColourFormatter(logging.Formatter):
    """Console format with one ANSI colour per level."""

    def __init__(self) -> None:
        super().__init__(fmt=CONSOLE_FORMAT)

    def format(self, record: logging.LogRecord) -> str:
        colour = ANSI_COLOUR_BY_LEVEL.get(record.levelno, "")
        return f"{colour}{super().format(record)}{ANSI_RESET}"


def _set_up_root_once() -> None:
    global _root_ready
    with _ROOT_LOCK:
        if _root_ready:
            return
        _root_ready = True

        root = logging.getLogger(ROOT_LOGGER_NAME)
        root.setLevel(logging.DEBUG)

        _accept_any_character(sys.stdout)
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(_ColourFormatter())
        root.addHandler(console)

        root.addHandler(_BufferHandler())

        file_handler = _daily_file_handler()
        if file_handler is not None:
            root.addHandler(file_handler)

        logging.getLogger("asyncio").addFilter(_is_not_client_disconnect)


def _accept_any_character(stream: object) -> None:
    """Escape what the stream cannot encode: a Windows pipe is cp1252, where an arrow would lose the line."""
    # Inside a DCC stdout is the software's own object, and a windowed exe has none.
    if isinstance(stream, io.TextIOWrapper):
        stream.reconfigure(errors="backslashreplace")


def _is_not_client_disconnect(record: logging.LogRecord) -> bool:
    """False when asyncio reports a client that closed its connection (WinError 10054): nothing went wrong."""
    error = record.exc_info[1] if record.exc_info else None
    return not isinstance(error, ConnectionResetError)


def _daily_file_handler() -> logging.FileHandler | None:
    """A handler on flux_<date>.log, or None when the log folder cannot be written."""
    log_dir = _log_dir()
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_dir / f"flux_{date.today().isoformat()}.log", encoding="utf-8")
    except OSError:
        return None
    handler.setFormatter(logging.Formatter(FILE_FORMAT, datefmt=FILE_TIME_FORMAT))
    return handler


def _log_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / "Flux" / "logs"


def _level_number(level_name: str | None) -> int:
    if not level_name:
        return 0
    return LEVEL_BY_NAME.get(level_name.upper(), 0)

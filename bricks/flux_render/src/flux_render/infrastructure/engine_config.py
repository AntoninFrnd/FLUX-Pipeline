"""The engine's limits.config: read over HTTP from the engine, rewritten in its network folder (locked screen).

The engine serves its config files over HTTP (as it does for the blades):
http://<engine>/Tractor/config?file=limits.config (read on a real engine on 2026-10-23).
"""

from __future__ import annotations

import os
import re
import shutil
import threading
import time
import urllib.request
from collections.abc import Mapping
from pathlib import Path

from flux_runtime.files import retry_refused

from flux_render.core.limits_config import (
    LIMITS_FILE,
    LimitsError,
    Shares,
    apply_shares,
    check_unlock,
    parse_shares,
    same_text,
)
from flux_render.core.studio_env import NEUTRAL_DEFAULT_SHARE

_TTL_S = 600.0  # set once a year: one read per 10 min is plenty
_FAIL_TTL_S = 60.0  # engine down: do not retry on every call
_TIMEOUT_S = 3.0
_ENGINE = re.compile(r"^[A-Za-z0-9_.-]+(:\d{1,5})?$")
_cache: dict[str, tuple[float, Shares | None]] = {}
_lock = threading.Lock()


def config_url(engine: str) -> str | None:
    """http://host[:port]/Tractor/config?file=limits.config, None without a valid engine."""
    engine = (engine or "").strip()
    if not engine or not _ENGINE.match(engine):
        return None
    return f"http://{engine}/Tractor/config?file={LIMITS_FILE}"


def engine_text(engine: str) -> str | None:
    """limits.config as the engine serves it (read only GET), None if unreachable."""
    url = config_url(engine)
    if url is None:
        return None
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT_S) as response:
            return response.read().decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return None


def fetch_shares(engine: str) -> Shares | None:
    """Shares of the engine, cached. None = unknown (no engine, unreachable, unreadable)."""
    url = config_url(engine)
    if url is None:
        return None
    with _lock:
        hit = _cache.get(url)
        if hit and time.time() - hit[0] < (_TTL_S if hit[1] is not None else _FAIL_TTL_S):
            return hit[1]
    text = engine_text(engine)
    shares = (parse_shares(text) or None) if text is not None else None
    with _lock:
        _cache[url] = (time.time(), shares)
    return shares


def read_local(config_dir: str) -> tuple[Path, str]:
    """(path, text) of limits.config in the configured network folder. Raises LimitsError."""
    folder = str(config_dir or "").strip()
    if not folder:
        raise LimitsError("Dossier de config du moteur non renseigne")
    path = Path(folder) / LIMITS_FILE
    if not path.is_file():
        raise LimitsError(f"{LIMITS_FILE} introuvable dans {Path(folder)}")
    return path, path.read_bytes().decode("utf-8")


def write_shares(
    config_dir: str, engine: str, teams: Mapping[str, object], phrase: str, default_share: str = NEUTRAL_DEFAULT_SHARE
) -> dict[str, object]:
    """Write the new Shares into the engine's limits.config (backup first). Raises LimitsError.

    Refused unless the file in that folder is the one the engine serves (wrong folder = never written).
    """
    check_unlock(phrase)
    path, text = read_local(config_dir)
    served = engine_text(engine)
    if served is None:
        raise LimitsError("Moteur injoignable : impossible de verifier que ce dossier est le sien, rien n'est ecrit")
    if not same_text(served, text):
        raise LimitsError(f"{path} n'est pas le {LIMITS_FILE} que sert le moteur : mauvais dossier, rien n'est ecrit")
    new = apply_shares(text, teams, default_share)

    backup = path.with_name(f"{LIMITS_FILE}.flux_{time.strftime('%Y%m%d_%H%M%S')}.bak")
    shutil.copy2(path, backup)
    temp = path.with_name(f".{LIMITS_FILE}.flux_tmp")
    temp.write_bytes(new.encode("utf-8"))
    retry_refused(lambda: os.replace(temp, path))
    with _lock:
        _cache.clear()
    return {"path": str(path), "backup": str(backup), "shares": parse_shares(new)}

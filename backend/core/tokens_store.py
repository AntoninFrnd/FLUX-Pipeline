# tokens_store.py — load and save a project's tokens.json through the repository.
#
# The document shape (sections, defaults, lookups) lives in the pure lib flux_naming.tokens;
# this module only adds the repository I/O.

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from flux_naming.tokens import TOKEN_SECTIONS, build_default_tokens, normalize_tokens
from flux_runtime.logs import get_logger

from core.repository_factory import get_repository

log = get_logger(__name__)

# Metadata frontier (V5): tokens.json goes through the repository. The document is
# a dict, addressed by its project folder (the resolver appends the file name).
_COLLECTION = "tokens"

# A project without tokens is read at every request: it is reported once per run.
_reported_missing: set[Path] = set()


def load_tokens(project_path: Path) -> dict[str, Any]:
    """Load tokens.json for *project_path*; defaults when absent or not of this convention."""
    tokens = normalize_tokens(get_repository().get(_COLLECTION, str(project_path)))
    if tokens is None:
        if project_path not in _reported_missing:
            _reported_missing.add(project_path)
            log.warning("tokens.json missing or invalid for %s, using defaults", project_path)
        return build_default_tokens()
    return tokens


def save_tokens(project_path: Path, tokens: dict[str, Any]) -> bool:
    """Write *tokens* to tokens.json atomically. Returns True on success."""
    ok = get_repository().set(_COLLECTION, str(project_path), tokens)
    if not ok:
        log.error("Failed to write tokens.json for %s", project_path)
    return ok


def add_token(project_path: Path, section: str, value: str, attach: object = None) -> bool:
    """Add *value* to *section* of tokens.json.

    List sections (type, step, step_shot, ep) append the value once. Dict sections store
    value -> *attach*: name -> its type, seq -> its episode (None without episodes),
    shot ("seq/shot") -> {} by default, task / task_shot -> {"default", "values"}.
    """
    if section not in TOKEN_SECTIONS:
        log.warning("Unknown token section %r, falling back to 'custom'", section)
        section = "custom"
    tokens = load_tokens(project_path)
    current = tokens.get(section)
    if isinstance(current, list):
        current = cast("list[str]", current)
        if value in current:
            return True
        current.append(value)
    else:
        tokens.setdefault(section, {})[value] = {} if attach is None and section == "shot" else attach
    log.debug("add_token %s/%s -> %r", section, value, attach)
    return save_tokens(project_path, tokens)


def remove_token(project_path: Path, section: str, value: str) -> bool:
    """Remove *value* from *section*. Returns True if it existed and was removed."""
    tokens = load_tokens(project_path)
    current = tokens.get(section)
    if not current or value not in current:
        return False
    if isinstance(current, list):
        cast("list[str]", current).remove(value)
    else:
        del current[value]
    return save_tokens(project_path, tokens)


def shot_keys(project_path: Path) -> list[tuple[str, str]]:
    """(seq, shot) of the shot tokens of the project, sorted ("010/0010" keys)."""
    tokens = load_tokens(Path(project_path)) or {}
    pairs: list[tuple[str, str]] = []
    for key in sorted(tokens.get("shot") or {}):
        seq, _, shot = str(key).partition("/")
        if seq and shot:
            pairs.append((seq, shot))
    return pairs

# tokens.py — shape of a project's tokens.json document (pure, no I/O, ADR 0097).
#
# tokens.json lists the values a project uses; it holds no paths (the path always comes from
# the layout template, flux_naming.layout). Loading and saving belongs to the host (FLUX:
# core.tokens_store, through its metadata repository).
#
#   type:      [char, props, ...]
#   name:      {jerome: char, ...}                 name -> type
#   step:      [geo, rig, ...]                     asset steps
#   step_shot: [layout, anim, ...]                 shot steps
#   task:      {rig: {default: rigging, values: [rigging, ...]}, ...}
#   task_shot: {anim: {default: blocking, values: [...]}, ...}
#   ep:        [010, ...]                          only when the project uses episodes
#   seq:       {010: "010" | null, ...}            seq -> ep (null without episodes)
#   shot:      {"010/0020": {}, ...}               "seq/shot" -> extra data
#   custom:    {}

from __future__ import annotations

from typing import Any, cast

from .constants import DEFAULT_ASSET_TASKS, DEFAULT_SHOT_TASKS, DEFAULT_TYPES

# A tokens.json document, as stored (JSON values).
TokensDocument = dict[str, Any]

TOKEN_SECTIONS = ("type", "name", "step", "step_shot", "task", "task_shot", "ep", "seq", "shot", "custom")
LIST_SECTIONS = ("type", "step", "step_shot", "ep")
DICT_SECTIONS = ("name", "task", "task_shot", "seq", "shot", "custom")

# (steps section, its task table, built-in default task of each step), for assets then shots.
STEP_TASK_TABLES = (
    ("step", "task", DEFAULT_ASSET_TASKS),
    ("step_shot", "task_shot", DEFAULT_SHOT_TASKS),
)


# ── bootstrap ─────────────────────────────────────────────────────────────────


def build_default_tokens() -> TokensDocument:
    """A fresh tokens document seeded with the default types, steps and tasks."""
    return {
        "type": list(DEFAULT_TYPES),
        "name": {},
        "step": list(DEFAULT_ASSET_TASKS),
        "step_shot": list(DEFAULT_SHOT_TASKS),
        "task": _task_table(DEFAULT_ASSET_TASKS),
        "task_shot": _task_table(DEFAULT_SHOT_TASKS),
        "ep": [],
        "seq": {},
        "shot": {},
        "custom": {},
    }


def normalize_tokens(raw: object) -> TokensDocument | None:
    """Complete a stored tokens document with missing sections and built-in entries.

    Returns None when *raw* is not a tokens document of this convention (not a dict or no
    "type" list); the caller then falls back to build_default_tokens(). Mutates and returns *raw*.
    """
    if not isinstance(raw, dict):
        return None
    document = cast("TokensDocument", raw)
    if not isinstance(document.get("type"), list):
        return None

    defaults = build_default_tokens()
    for section in LIST_SECTIONS:
        own = _own_list(document, section)
        added = [value for value in defaults[section] if value not in own]
        document[section] = own + added
    for section in DICT_SECTIONS:
        own = _own_dict(document, section)
        document[section] = {**defaults[section], **own}

    # Every listed step has a task entry with a default, listed first among its values.
    for steps_section, table_section, built_in in STEP_TASK_TABLES:
        table = document[table_section]
        for step in document[steps_section]:
            table[step] = _normalized_task_entry(table.get(step), step, built_in)
    return document


def _task_table(defaults: dict[str, str]) -> dict[str, dict[str, Any]]:
    table: dict[str, dict[str, Any]] = {}
    for step, task in defaults.items():
        table[step] = {"default": task, "values": [task]}
    return table


def _own_list(document: TokensDocument, section: str) -> list[Any]:
    value = document.get(section)
    if isinstance(value, list):
        return cast("list[Any]", value)
    return []


def _own_dict(document: TokensDocument, section: str) -> dict[str, Any]:
    value = document.get(section)
    if isinstance(value, dict):
        return cast("dict[str, Any]", value)
    return {}


def _normalized_task_entry(entry: object, step: str, built_in: dict[str, str]) -> dict[str, Any]:
    stored = cast("dict[str, Any]", entry) if isinstance(entry, dict) else {}
    default = stored.get("default") or built_in.get(step) or step
    values = [value for value in stored.get("values", []) if isinstance(value, str)]
    if default not in values:
        values.insert(0, default)
    return {"default": default, "values": values}


# ── query ─────────────────────────────────────────────────────────────────────


def default_task(tokens: TokensDocument, step: str, is_shot: bool = False) -> str:
    """Default task of *step* (falls back to the built-in table, then to the step itself)."""
    entry = _task_entry(tokens, step, is_shot)
    if entry.get("default"):
        return cast("str", entry["default"])
    built_in = DEFAULT_SHOT_TASKS if is_shot else DEFAULT_ASSET_TASKS
    return built_in.get(step, step)


def tasks_of(tokens: TokensDocument, step: str, is_shot: bool = False) -> list[str]:
    """Task values of *step*, or its default task alone when none are listed."""
    values = cast("list[str]", list(_task_entry(tokens, step, is_shot).get("values", [])))
    return values or [default_task(tokens, step, is_shot)]


def _task_entry(tokens: TokensDocument, step: str, is_shot: bool) -> dict[str, Any]:
    table = _own_dict(tokens, "task_shot" if is_shot else "task")
    return _own_dict(table, step)


def type_of_name(tokens: TokensDocument, name: str) -> str | None:
    """Asset type of *name*, or None if the name is unknown."""
    return tokens.get("name", {}).get(name)


def names_of_type(tokens: TokensDocument, type_: str) -> list[str]:
    """Sorted asset names of type *type_*."""
    names = [name for name, name_type in tokens.get("name", {}).items() if name_type == type_]
    return sorted(names)


def ep_of_seq(tokens: TokensDocument, seq: str) -> str | None:
    """Episode of *seq* (None for a project without episodes or an unknown seq)."""
    return tokens.get("seq", {}).get(seq) or None


def shots_of_seq(tokens: TokensDocument, seq: str) -> list[str]:
    """Sorted shot names of *seq*, read from the "seq/shot" keys."""
    prefix = f"{seq}/"
    shots = [key[len(prefix) :] for key in tokens.get("shot", {}) if key.startswith(prefix)]
    return sorted(shots)


def shot_key(seq: str, shot: str) -> str:
    """Key of a shot in the "shot" section: "seq/shot"."""
    return f"{seq}/{shot}"

"""What an importer entity is: its keys, its normal form, its publish base, and the reverse read of a path.

An entity is a parse_filename()-shaped dict: an asset {type, name} or a shot {ep?, seq, shot}, plus
{step, task, variant}. Its publish base names every file the publisher wrote for it (ADR 0097).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from flux_naming.constants import ASSETS_DIR, DEFAULT_VARIANT, LAST_LABEL, RESERVED_DIRS, SHOTS_DIR
from flux_naming.naming import build_filename, get_base_name, is_version_label
from flux_naming.tokens import TokensDocument, tasks_of

ENTITY_KEYS = ("type", "name", "ep", "seq", "shot", "step", "task", "variant")

# Token sections the importer menus need.
IMPORT_TOKEN_SECTIONS = ("type", "name", "step", "step_shot", "task", "task_shot", "ep", "seq", "shot")

# What a caller hands in: entity keys, extra keys ignored, missing ones empty.
Entity = Mapping[str, object]


def normalized_entity(entity: Entity) -> dict[str, str]:
    """Every entity key, lowercased and stripped, with the default variant when none is given."""
    normalized: dict[str, str] = {}
    for key in ENTITY_KEYS:
        value = entity.get(key) or ""
        normalized[key] = str(value).strip().lower()
    normalized["variant"] = normalized["variant"] or DEFAULT_VARIANT
    return normalized


def entity_key(entity: Entity) -> str:
    """One string per entity, for caches."""
    normalized = normalized_entity(entity)
    return ":".join(normalized[key] for key in ENTITY_KEYS)


def entity_base(project_token: str, entity: Entity) -> str:
    """Publish base of *entity*: project_..._step_task_variant, no version.

    Raises KeyError when the naming refuses its tokens.
    """
    tokens: dict[str, object] = dict(normalized_entity(entity))
    tokens["is_shot"] = bool(tokens["seq"])
    tokens["project"] = project_token
    tokens["version"] = LAST_LABEL
    return get_base_name(build_filename(tokens))


def import_menus(tokens: TokensDocument) -> dict[str, object]:
    """Token sections of the importer menus, plus "tasks": {"asset"|"shot": {step: [tasks]}}."""
    menus: dict[str, object] = {section: tokens.get(section) for section in IMPORT_TOKEN_SECTIONS}
    menus["tasks"] = {
        "asset": _tasks_by_step(tokens, "step", is_shot=False),
        "shot": _tasks_by_step(tokens, "step_shot", is_shot=True),
    }
    return menus


def path_to_tokens(rel_parts: Sequence[str], episodes: Collection[str]) -> dict[str, str]:
    """Read the project folder template back from path segments relative to the project root.

    assets/{type}/{name}/{step}/{task}/{variant}/{version}/...
    shots/[{ep}/]{seq}/{shot}/{step}/{task}/{variant}/{version}/...
    Returns {type, name, ep, seq, shot, step, task, variant, version}, "" when absent. A file segment (with a dot)
    ends the walk; a reserved folder (usd/, work/) ends it before the step, so the asset's USD folder is never read
    as a step. *episodes* are the project's episode tokens: they tell shots/{ep}/ from shots/{seq}/.
    """
    result: dict[str, str] = dict.fromkeys((*ENTITY_KEYS, "version"), "")
    folders = _leading_folders(rel_parts)
    if not folders:
        return result

    root, rest = folders[0], folders[1:]
    if root == ASSETS_DIR:
        entity_keys = ("type", "name")
    elif root == SHOTS_DIR and rest and rest[0] in episodes:
        entity_keys = ("ep", "seq", "shot")
    elif root == SHOTS_DIR:
        entity_keys = ("seq", "shot")
    else:
        return result

    # The walk stops at the first missing or reserved folder (usd/, work/, last/); what was read stays.
    for key in (*entity_keys, "step", "task", "variant"):
        if not rest or rest[0] in RESERVED_DIRS:
            return result
        result[key] = rest.pop(0)

    if rest and is_version_label(rest[0]):
        result["version"] = rest[0]
    return result


def _tasks_by_step(tokens: TokensDocument, section: str, *, is_shot: bool) -> dict[str, list[str]]:
    steps: list[str] = tokens.get(section) or []
    return {step: tasks_of(tokens, step, is_shot) for step in steps}


def _leading_folders(rel_parts: Sequence[str]) -> list[str]:
    """Lowercased folder segments, up to the first file name (a segment with a dot)."""
    folders: list[str] = []
    for part in rel_parts:
        if not part:
            continue
        if "." in part:
            break
        folders.append(part.lower())
    return folders

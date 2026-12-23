"""Personal notifications (ADR 0045): which journal events concern ONE artist.

The caller gives the events of a project, the artist's follow list (the production favorites of their
account), the steps assigned to them and how to read the tokens of a published file name. Scope is always
one project: an event of another project never comes out.

Follow keys share the favorites list of the front (hooks/useFavorites.ts):
    "<project>|<type>/<name>|<step>[|<task>]"   a followed step (asset or shot)
    "<project>|<seq>/<shot>|*"                   a followed shot (every step)
Token values are lowercase (ADR 0097). Reasons, strongest first: followed_shot, favorite, assigned.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, cast

from flux_activity.core.ports import Names
from flux_activity.core.records import Entry

SHOT_WILDCARD = "*"
REASONS = ("followed_shot", "favorite", "assigned")
SCOPES = ("self", "global")

# The tokens of a published file name (seq, shot, type, name, step, task, is_shot), None when it is not one.
ParseFile = Callable[[str], Mapping[str, Any] | None]

# (entity, step) pairs: entity "seq/shot" or "type/name".
Assignments = set[tuple[str, str]]


def followed_shots(favorites: list[str], project: str) -> list[tuple[str, str]]:
    """(seq, shot) pairs the artist follows in *project*, in list order, without duplicates."""
    shots: list[tuple[str, str]] = []

    for key in favorites:
        parts = _split_key(key)
        if parts is None or parts[0] != project or parts[2] != SHOT_WILDCARD:
            continue
        seq, _, shot = parts[1].partition("/")
        if (seq, shot) not in shots:
            shots.append((seq, shot))

    return shots


def assignments(production: Mapping[str, Any], user: str, names: Names) -> Assignments:
    """The (entity, step) pairs assigned to *user* in a production document.

    step_details keys are "step" or "step|task"; a planning row also matches through each of its step
    tokens (what a publish file carries). Assignee names compare case-insensitively, renames followed.
    """
    who = _upper_current(user.strip(), names)
    if not who:
        return set()

    found: Assignments = set()
    for entity, entity_key in _entities(production):
        mine = _steps_assigned_in(entity, who, names)
        if not mine:
            continue

        rows: list[Mapping[str, Any]] = entity.get("steps") or []
        for row in rows:
            name = str(row.get("name", ""))
            if name in mine:
                tokens: list[object] = row.get("step_tokens") or []
                found.add((entity_key, name))
                found.update((entity_key, str(token)) for token in tokens)

        # Inherited or virtual rows have no planning row of their own.
        found.update((entity_key, name) for name in mine)

    return found


def publish_entity(parsed: Mapping[str, Any]) -> str:
    """ "seq/shot" or "type/name" of the tokens of a published file."""
    if parsed.get("is_shot"):
        return f"{parsed.get('seq', '')}/{parsed.get('shot', '')}"
    return f"{parsed.get('type', '')}/{parsed.get('name', '')}"


def reason_for(
    event: Entry, *, project: str, favorites: list[str], assigned: Assignments, parse_file: ParseFile
) -> str | None:
    """Why *event* concerns the artist (one of REASONS), or None. An event of another project never does."""
    if event.get("project") != project:
        return None

    filename = str(event.get("file") or "")
    parsed = parse_file(filename) if filename else None
    if not parsed:
        return None

    entity = publish_entity(parsed)
    step = parsed.get("step", "")
    task = parsed.get("task", "")

    best: str | None = None
    for key in favorites:
        parts = _split_key(key)
        if parts is None or parts[0] != project or parts[1] != entity:
            continue
        if parts[2] == SHOT_WILDCARD:
            if parsed.get("is_shot"):
                return "followed_shot"
            continue
        if parts[2] == step and (not parts[3] or parts[3] == task):
            best = "favorite"

    if best:
        return best
    if (entity, step) in assigned:
        return "assigned"
    return None


def personal_feed(
    events: list[Entry],
    *,
    project: str,
    scope: str,
    favorites: list[str],
    assigned: Assignments,
    names: Names,
    parse_file: ParseFile,
) -> list[Entry]:
    """The events of *project* with their "reason", in the given order, one per repeated line.

    Scope "self" keeps only the events with a reason; "global" keeps every event of the project.
    """
    feed: list[Entry] = []
    seen: set[tuple[object, ...]] = set()

    for event in events:
        if event.get("project") != project:
            continue

        # A status change or a multi-file update logs identical lines in the same minute: one is enough.
        minute = str(event.get("time", ""))[:5]
        said = (event.get("action"), event.get("file"), event.get("text"))
        key = (_current(event.get("user"), names), *said, event.get("date"), minute)
        if key in seen:
            continue
        seen.add(key)

        reason = reason_for(event, project=project, favorites=favorites, assigned=assigned, parse_file=parse_file)
        if scope == "self" and reason is None:
            continue

        shown = {**event, "reason": reason}
        if "user" in shown:
            shown["user"] = _current(shown["user"], names)
        feed.append(shown)

    return feed


def _split_key(key: str) -> tuple[str, str, str, str] | None:
    parts = str(key).split("|")
    if len(parts) < 3 or "/" not in parts[1]:
        return None
    return parts[0], parts[1], parts[2], (parts[3] if len(parts) > 3 else "")


def _entities(production: Mapping[str, Any]) -> list[tuple[Mapping[str, Any], str]]:
    """Every shot ("seq/shot") and asset ("type/name") of a production document, with its key."""
    seq_names: dict[object, str] = {}
    for seq in production.get("sequences", []):
        seq_names[seq.get("id")] = str(seq.get("name", ""))
    entities: list[tuple[Mapping[str, Any], str]] = []

    for shot in production.get("shots", []):
        entities.append((shot, f"{seq_names.get(shot.get('seq_id'), '')}/{shot.get('name', '')}"))
    for asset in production.get("assets", []):
        entities.append((asset, f"{asset.get('type', '')}/{asset.get('name', '')}"))

    return entities


def _steps_assigned_in(entity: Mapping[str, Any], who: str, names: Names) -> set[str]:
    """Lowercase step names of *entity* whose assignee list holds *who* (an upper-case current name)."""
    steps: set[str] = set()

    details_by_step: Mapping[str, object] = entity.get("step_details") or {}
    for key, details in details_by_step.items():
        if not isinstance(details, Mapping):
            continue
        assignees = str(cast("Mapping[str, object]", details).get("assignee") or "").split(",")
        current_names: set[str] = set()
        for name in assignees:
            current_names.add(_upper_current(name.strip(), names))

        if who in current_names:
            steps.add(str(key).split("|")[0].lower())

    return steps


def _upper_current(name: str, names: Names) -> str:
    return names.current(name).upper() if name else ""


def _current(value: object, names: Names) -> object:
    """The current name when *value* is a name; any other stored value unchanged."""
    if isinstance(value, str) and value:
        return names.current(value)
    return value

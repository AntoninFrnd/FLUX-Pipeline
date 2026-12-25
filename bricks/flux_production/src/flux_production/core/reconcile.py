"""Link publishes to the planning: (entity, step row, task) found or created for each publish.

Idempotent and pure: the caller passes the loaded planning, the publish events and what the disk scan found;
reconcile enriches the planning in place (auto assets / sequences / shots / step rows, mined tasks) and returns
the publishes of each step row for the front.

File names follow ADR 0097 and are read by the one parser, flux_naming.parse_published_filename:
    asset {project}_{type}_{name}_{step}_{task}_{variant}_{version}.ext
    shot  {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version}.ext
The step matches a row's `step_tokens`, the task feeds the row's `known_tasks`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from flux_naming.naming import parse_published_filename

from flux_production.core import planning
from flux_production.core.ports import Document
from flux_production.core.tombstones import is_archived

# dest_folder of an activity event: "$FLUX/DOSSIER_PROJETS/<project>/<path inside the project>".
FLUX_PREFIX = "$FLUX/"
PROJECTS_FOLDER = "dossier_projets"
NO_NUMBER = 10**9

# What _place returns for a publish of a deleted shot: neither placed nor unmatched.
_SKIPPED: Any = object()

# (entity, row, normalised path_override) of every row the user rerouted.
OverrideRow = tuple[Document, Document, str]
PublishesByStep = dict[str, list[Document]]


def parse_publish_event(event: Document) -> Document | None:
    """Tokens of an activity publish entry (flux_naming.parse_published_filename), or None."""
    filename = event.get("file") or ""
    if not filename:
        return None
    return parse_published_filename(filename)


def reconcile(
    production: Document,
    events: list[Document],
    disk_assets: list[Document] | None = None,
    disk_shots: list[Document] | None = None,
) -> tuple[Document, PublishesByStep, list[Document]]:
    """Enrich *production* in place; return (production, publishes_by_step, unmatched).

    - publishes_by_step: {"<entity_id>|<row_id>": [event, ...]} newest first; entity_id is an asset id or a
      shot id. Each event gets "step" and "task" (the parsed slots, task "" when unknown).
    - unmatched: events that could not be parsed (kept for debug).
    """
    publishes_by_step: PublishesByStep = {}
    unmatched: list[Document] = []

    # Oldest first so the known_tasks order follows the chronology; the buckets are reversed at the end.
    oldest_first = sorted(events, key=lambda event: (event.get("date", ""), event.get("time", "")))
    override_rows = _override_rows(production)

    for event in oldest_first:
        placed = _place(production, event, override_rows)
        if placed is None:
            unmatched.append(event)
            continue
        if placed is _SKIPPED:
            continue

        entity, row, step, task = placed
        planning.add_known_task(row, task)
        publishes_by_step.setdefault(f"{entity['id']}|{row['id']}", []).append({**event, "task": task, "step": step})

    for bucket in publishes_by_step.values():
        bucket.reverse()

    _adopt_disk(production, disk_assets or [], disk_shots or [])
    return production, publishes_by_step, unmatched


def match_or_create_asset_step(production: Document, tokens: Document) -> tuple[Document, Document] | None:
    """The (asset, step row) that owns *tokens*, created when missing; None when a slot is empty."""
    type_, name, step = tokens.get("type", ""), tokens.get("name", ""), tokens.get("step", "")
    if not type_ or not name or not step:
        return None

    asset = planning.find_asset(production, type_, name)
    if asset is None:
        asset = planning.add_asset(production, type_, name, origin="auto")
    return asset, _row_of(asset, step)


def match_or_create_seq_shot_step(production: Document, tokens: Document) -> tuple[Document, Document, Document] | None:
    """The (sequence, shot, step row) of a shot publish, created when missing; None when a slot is empty."""
    seq_name, shot_name, step = tokens.get("seq", ""), tokens.get("shot", ""), tokens.get("step", "")
    if not seq_name or not shot_name or not step:
        return None

    sequence, shot = _seq_shot(production, seq_name, shot_name)
    if shot is None:
        return None
    return sequence, shot, _row_of(shot, step)


def _place(
    production: Document, event: Document, override_rows: list[OverrideRow]
) -> tuple[Document, Document, str, str] | None:
    """(entity, row, step, task) the event belongs to, None when unmatched, _SKIPPED when archived."""
    by_override = _override_match(event, override_rows)
    if by_override is not None:
        entity, row, task = by_override
        return entity, row, row.get("name", ""), task

    tokens = parse_publish_event(event)
    if tokens is None:
        return None

    if tokens.get("is_shot"):
        # A publish made before its shot was deleted must not bring the shot back.
        when = f"{event.get('date', '')} {event.get('time', '')}".strip()
        if is_archived(production, tokens["seq"], tokens["shot"], when):
            return _SKIPPED
        matched = match_or_create_seq_shot_step(production, tokens)
        entity_row = (matched[1], matched[2]) if matched else None
    else:
        entity_row = match_or_create_asset_step(production, tokens)

    if entity_row is None:
        return None
    entity, row = entity_row
    return entity, row, tokens.get("step", ""), tokens.get("task", "")


def _override_rows(production: Document) -> list[OverrideRow]:
    """Rows rerouted by a path_override: tried BEFORE the token route."""
    rows: list[OverrideRow] = []
    for entity in production["assets"] + production["shots"]:
        for row in entity.get("steps", []):
            override = (row.get("path_override") or "").strip()
            if override:
                rows.append((entity, row, _normalize_rel(override)))
    return rows


def _override_match(event: Document, override_rows: list[OverrideRow]) -> tuple[Document, Document, str] | None:
    """(entity, row, task or "") when the event's folder sits under a row's path_override.

    The child folder right under the override is the task.
    """
    rel = _event_rel_path(event)
    if rel is None:
        return None

    for entity, row, override in override_rows:
        if not override:
            continue
        if rel == override or rel.startswith(override + "/"):
            tail = rel[len(override) :].strip("/")
            task = tail.split("/", 1)[0] if tail else ""
            return entity, row, task
    return None


def _normalize_rel(path: str) -> str:
    return path.replace("\\", "/").strip("/").lower()


def _event_rel_path(event: Document) -> str | None:
    """The project-relative path of the event's dest_folder, lowercase, or None."""
    dest = event.get("dest_folder") or ""
    if not dest:
        return None

    normalized = dest.replace("\\", "/")
    if normalized.startswith(FLUX_PREFIX):
        normalized = normalized[len(FLUX_PREFIX) :]

    parts = normalized.split("/")
    if len(parts) >= 2 and parts[0].lower() == PROJECTS_FOLDER:
        # Drop the projects folder and the project name: what is left is inside the project.
        parts = parts[2:]
    inside = "/".join(parts).strip("/").lower()
    return inside or None


def _row_of(entity: Document, step: str) -> Document:
    row = planning.find_step(entity, step)
    if row is None:
        row = planning.add_step(entity, name=step, step_tokens=[step], origin="auto")
    return row


def _seq_shot(production: Document, seq_name: str, shot_name: str) -> tuple[Document, Document | None]:
    sequence = planning.find_sequence(production, seq_name)
    if sequence is None:
        sequence = _insert_by_number(production, "sequences", seq_name, _new_auto_sequence(seq_name))
    if not shot_name:
        return sequence, None

    shot = planning.find_shot(production, sequence["id"], shot_name)
    if shot is None:
        seq_id = sequence["id"]
        shot = _insert_by_number(
            production,
            "shots",
            shot_name,
            _new_auto_shot(seq_id, shot_name),
            is_sibling=lambda entry: entry.get("seq_id") == seq_id,
        )
    return sequence, shot


def _new_auto_sequence(name: str) -> Callable[[], Document]:
    def make() -> Document:
        return {
            "id": planning.new_id("seq"),
            "name": name,
            "label": "",
            "steps": [],
            "assets": [],
            "step_details": {},
            "notes": "",
            "origin": "auto",
        }

    return make


def _new_auto_shot(seq_id: str, name: str) -> Callable[[], Document]:
    def make() -> Document:
        return {
            "id": planning.new_id("shot"),
            "seq_id": seq_id,
            "name": name,
            "label": "",
            "inherit_steps": True,
            "inherit_assets": True,
            "steps": [],
            "assets": [],
            "step_details": {},
            "origin": "auto",
        }

    return make


def _number(name: str) -> int | None:
    text = str(name or "")
    return int(text) if text.isdigit() else None


def _insert_by_number(
    production: Document,
    key: str,
    name: str,
    make: Callable[[], Document],
    is_sibling: Callable[[Document], bool] | None = None,
) -> Document:
    """Create an auto entity, numerically placed among its *auto* siblings.

    User-placed entities (origin "user") keep their exact order value; the new auto entity slides in next to
    the first auto sibling with a strictly greater number (or after every auto when none is greater). Only
    auto orders shift: user positions never move.
    """
    entities = production.setdefault(key, [])
    siblings: list[Document] = []
    for entry in entities:
        if is_sibling is None or is_sibling(entry):
            siblings.append(entry)

    number = _number(name)
    after_all = max((entry.get("order", 0) for entry in siblings), default=-1) + 1

    if number is None or not siblings:
        created = make()
        created["order"] = after_all
        entities.append(created)
        return created

    autos: list[Document] = []
    for entry in siblings:
        if (entry.get("origin") or "user") == "auto":
            autos.append(entry)
    autos.sort(key=lambda entry: entry.get("order", 0))

    greater: Document | None = None
    for auto in autos:
        auto_number = _number(auto.get("name", "")) or NO_NUMBER
        if auto_number > number:
            greater = auto
            break
    if greater is not None:
        position = greater.get("order", 0)
    elif autos:
        position = autos[-1].get("order", -1) + 1
    else:
        position = after_all

    sibling_ids = {entry["id"] for entry in siblings}
    for entry in entities:
        if entry["id"] in sibling_ids and entry.get("order", 0) >= position:
            entry["order"] = entry.get("order", 0) + 1

    created = make()
    created["order"] = position
    entities.append(created)
    return created


def _adopt_disk(production: Document, disk_assets: list[Document], disk_shots: list[Document]) -> None:
    """Adopt assets / shots made on disk outside the Production tab, with their step and task folders."""
    for found in disk_assets:
        if not found.get("type") or not found.get("name"):
            continue
        asset = planning.find_asset(production, found["type"], found["name"])
        if asset is None:
            asset = planning.add_asset(production, found["type"], found["name"], origin="auto")
        _adopt_steps(asset, found.get("steps", []))

    for found in disk_shots:
        if not found.get("seq"):
            continue
        _sequence, shot = _seq_shot(production, found["seq"], found.get("shot") or "")
        if shot is not None:
            _adopt_steps(shot, found.get("steps", []))


def _adopt_steps(entity: Document, steps: list[Document]) -> None:
    for entry in steps:
        step = entry.get("step") or ""
        if not step:
            continue
        row = _row_of(entity, step)
        for task in entry.get("tasks", []):
            planning.add_known_task(row, task)

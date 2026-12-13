# reconcile.py — auto-liaison publish <-> (entity, step row, task).
#
# Idempotent, pure functions. No IO. Callers pass the loaded production dict
# plus the list of publish events; reconcile enriches production in place (auto
# assets / sequences / shots / step rows + mined tasks) and returns
# publishes_by_step for the frontend.
#
# Filenames follow ADR 0097 and are read by the one parser, flux_naming.parse_filename:
#   asset {project}_{type}_{name}_{step}_{task}_{variant}_{version}.ext
#   shot  {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version}.ext
# The step matches a row's `step_tokens`, the task feeds the row's `known_tasks`.

from __future__ import annotations

from typing import Any

from core.logger import get_logger
from flux_naming.naming import parse_filename
from features.production import production_store as store
from features.production.archive import is_archived

log = get_logger(__name__)


def _parse_num(name: str) -> int | None:
    return int(name) if str(name or "").isdigit() else None


def _insert_seq_by_number(production: dict, name: str) -> dict:
    """Create an auto sequence numerically placed among *other auto* siblings.

    User-placed sequences (``origin='user'``) keep their exact order value;
    the new auto seq slides in next to the first auto sibling with a
    strictly greater number (or after every auto if none is greater).
    Only auto orders shift — user positions never move.
    """
    return _insert_entity_numerically(
        production, "sequences", _parse_num(name),
        make=lambda: {
            "id": store.new_id("seq"), "name": name, "label": "",
            "steps": [], "assets": [], "step_details": {}, "notes": "", "origin": "auto",
        },
    )


def _insert_shot_by_number(production: dict, seq_id: str, name: str) -> dict:
    return _insert_entity_numerically(
        production, "shots", _parse_num(name),
        sibling_filter=lambda s: s.get("seq_id") == seq_id,
        make=lambda: {
            "id": store.new_id("shot"), "seq_id": seq_id, "name": name, "label": "",
            "inherit_steps": True, "inherit_assets": True,
            "steps": [], "assets": [], "step_details": {}, "origin": "auto",
        },
    )


def _insert_entity_numerically(production: dict, key: str, num: int | None, make,
                               sibling_filter=None) -> dict:
    entities = production.setdefault(key, [])
    siblings = [e for e in entities if (sibling_filter is None or sibling_filter(e))]
    if num is None or not siblings:
        # No numeric hint or empty list: append at the end.
        pos = max((e.get("order", 0) for e in siblings), default=-1) + 1
        obj = make(); obj["order"] = pos
        entities.append(obj)
        return obj
    # Position among AUTO siblings only, using order as the ranking axis.
    autos = sorted(
        [e for e in siblings if (e.get("origin") or "user") == "auto"],
        key=lambda e: e.get("order", 0),
    )
    greater = next(
        (a for a in autos if (_parse_num(a.get("name", "")) or 10**9) > num),
        None,
    )
    if greater is not None:
        pos = greater.get("order", 0)
    else:
        # No auto with a greater number → place after the last auto (if any),
        # else at the very end.
        pos = (autos[-1].get("order", -1) + 1) if autos else \
              max((e.get("order", 0) for e in siblings), default=-1) + 1
    sibling_ids = {e["id"] for e in siblings}
    for e in entities:
        if e["id"] in sibling_ids and e.get("order", 0) >= pos:
            e["order"] = e.get("order", 0) + 1
    obj = make(); obj["order"] = pos
    entities.append(obj)
    return obj


def parse_publish_event(event: dict[str, Any]) -> dict[str, Any] | None:
    """Tokens of an activity publish entry (flux_naming.parse_filename), or None."""
    filename = event.get("file") or ""
    return parse_filename(filename) if filename else None


# ── path-override matching ───────────────────────────────────────────────────
# dest_folder is stored in activite.json as a portable "$FLUX/…" prefix; we
# strip that and compare it against the row's path_override the user set. When
# the event's folder sits under the override, the publish belongs to that row.
# The immediate child folder (relative to the override) is used as the task.

_FLUX_PREFIX = "$FLUX/"


def _normalize_rel(p: str) -> str:
    return p.replace("\\", "/").strip("/").lower()


def _event_rel_path(event: dict) -> str | None:
    """Return the project-relative posix path for *event.dest_folder*, or None.

    dest_folder in activite.json looks like
      "$FLUX/DOSSIER_PROJETS/<projectName>/<rel path inside project>"
    We normalise to lowercase and drop the trailing slash for comparison.
    """
    dest = event.get("dest_folder") or ""
    if not dest:
        return None
    norm = dest.replace("\\", "/")
    if norm.startswith(_FLUX_PREFIX):
        norm = norm[len(_FLUX_PREFIX):]
    # Strip "DOSSIER_PROJETS/<project>/" — leave the intra-project relative part.
    parts = norm.split("/")
    if len(parts) >= 2 and parts[0].lower() == "dossier_projets":
        parts = parts[2:]  # drop the project name segment too
    inside = "/".join(parts).strip("/").lower()
    return inside or None


def _try_override_match(event: dict, override_rows: list[tuple[dict, dict, str]]
                        ) -> tuple[dict, dict, str] | None:
    """(entity, row, task_or_empty) if the event sits under a row's path_override."""
    rel = _event_rel_path(event)
    if rel is None:
        return None
    for entity, row, ovr in override_rows:
        if not ovr:
            continue
        if rel == ovr or rel.startswith(ovr + "/"):
            tail = rel[len(ovr):].strip("/")
            return entity, row, (tail.split("/", 1)[0] if tail else "")
    return None


# ── matching ─────────────────────────────────────────────────────────────────

def _row_of(entity: dict, step: str) -> dict:
    row = store.find_step(entity, step)
    if row is None:
        row = store.add_step(entity, name=step, step_tokens=[step], origin="auto")
    return row


def match_or_create_asset_step(production: dict, tokens: dict) -> tuple[dict, dict] | None:
    """Locate (or create) the (asset, step row) that owns *tokens*. None when a slot is
    missing. Mutates *production* when an asset or row is auto-created."""
    type_, name, step = tokens.get("type", ""), tokens.get("name", ""), tokens.get("step", "")
    if not type_ or not name or not step:
        return None
    asset = store.find_asset(production, type_, name)
    if asset is None:
        asset = store.add_asset(production, type_, name, origin="auto")
    return asset, _row_of(asset, step)


def _seq_shot(production: dict, seq_name: str, shot_name: str) -> tuple[dict, dict | None]:
    seq = store.find_sequence(production, seq_name)
    if seq is None:
        seq = _insert_seq_by_number(production, seq_name)
    if not shot_name:
        return seq, None
    shot = store.find_shot(production, seq["id"], shot_name)
    if shot is None:
        shot = _insert_shot_by_number(production, seq["id"], shot_name)
    return seq, shot


def match_or_create_seq_shot_step(production: dict, tokens: dict) -> tuple[dict, dict, dict] | None:
    """Locate (or create) the (sequence, shot, step row) of a shot publish. None when a
    slot is missing. Mutates *production* when something is auto-created."""
    seq_name, shot_name, step = tokens.get("seq", ""), tokens.get("shot", ""), tokens.get("step", "")
    if not seq_name or not shot_name or not step:
        return None
    seq, shot = _seq_shot(production, seq_name, shot_name)
    return seq, shot, _row_of(shot, step)


# ── main entry ───────────────────────────────────────────────────────────────

def reconcile(
    production: dict,
    events: list[dict],
    disk_assets: list[dict] | None = None,
    disk_shots: list[dict] | None = None,
) -> tuple[dict, dict[str, list[dict]], list[dict]]:
    """Enrich *production* in place, return (production, publishes_by_step, unmatched).

    - production        : same dict, with auto entities / rows + mined tasks.
    - publishes_by_step : { "<entity_id>|<row_id>": [event, ...] } newest-first.
                          entity_id is an asset id or a shot id. Each event gets
                          "step" and "task" (the parsed slots, task "" when unknown).
    - unmatched         : events that could not be parsed (kept for debug).
    """
    publishes_by_step: dict[str, list[dict]] = {}
    unmatched: list[dict] = []

    # Oldest → newest so the known_tasks order reflects chronology; reversed below.
    sorted_events = sorted(events, key=lambda e: (e.get("date", ""), e.get("time", "")))

    # Rows rerouted by a path_override are tried BEFORE the token route.
    override_rows: list[tuple[dict, dict, str]] = []
    for entity in production["assets"] + production["shots"]:
        for row in entity.get("steps", []):
            ovr = (row.get("path_override") or "").strip()
            if ovr:
                override_rows.append((entity, row, _normalize_rel(ovr)))

    for event in sorted_events:
        matched_by_override = _try_override_match(event, override_rows)
        if matched_by_override is not None:
            entity, row, task = matched_by_override
            store.add_known_task(row, task)
            publishes_by_step.setdefault(f"{entity['id']}|{row['id']}", []).append({
                **event, "task": task, "step": row.get("name", ""),
            })
            continue

        tokens = parse_publish_event(event)
        if tokens is None:
            unmatched.append(event)
            continue

        if tokens.get("is_shot"):
            # A publish made before its shot was deleted must not bring the shot back.
            when = f"{event.get('date', '')} {event.get('time', '')}".strip()
            if is_archived(production, tokens["seq"], tokens["shot"], when):
                continue
            matched = match_or_create_seq_shot_step(production, tokens)
            entity_row = (matched[1], matched[2]) if matched else None
        else:
            entity_row = match_or_create_asset_step(production, tokens)
        if entity_row is None:
            unmatched.append(event)
            continue
        entity, row = entity_row
        store.add_known_task(row, tokens.get("task", ""))
        publishes_by_step.setdefault(f"{entity['id']}|{row['id']}", []).append({
            **event, "task": tokens.get("task", ""), "step": tokens.get("step", ""),
        })

    for bucket in publishes_by_step.values():
        bucket.reverse()

    # ── disk-scan phase ──────────────────────────────────────────────────────
    # On-disk assets / shots made outside the Production tab: adopt the entity, its
    # non-empty step folders as rows and their task folders as known tasks.
    for da in disk_assets or []:
        if not da.get("type") or not da.get("name"):
            continue
        asset = store.find_asset(production, da["type"], da["name"])
        if asset is None:
            asset = store.add_asset(production, da["type"], da["name"], origin="auto")
        _adopt_steps(asset, da.get("steps", []))

    for ds in disk_shots or []:
        if not ds.get("seq"):
            continue
        _seq, shot = _seq_shot(production, ds["seq"], ds.get("shot") or "")
        if shot is not None:
            _adopt_steps(shot, ds.get("steps", []))

    return production, publishes_by_step, unmatched


def _adopt_steps(entity: dict, steps: list[dict]) -> None:
    for entry in steps:
        step = entry.get("step") or ""
        if not step:
            continue
        row = _row_of(entity, step)
        for task in entry.get("tasks", []):
            store.add_known_task(row, task)

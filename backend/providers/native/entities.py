# Native Entities provider: the flux_contracts Entities view of production.json.
#
# Read only. Mapping (bricks milestone 1, step 3; schema ADR 0097, values lowercase):
#   asset    -> EntityRef(kind "entity:asset", name), type "type:<type>"
#   sequence -> EntityRef(kind "entity:sequence", name)
#   shot     -> EntityRef(kind "entity:shot", name, parent=<its sequence>)
#   episode  -> none (Production ignores episodes; the kind exists for Kitsu series)
#   task     -> Task per planning row of entity["steps"]: name = row name, steps
#               "step:<step_tokens>", status/assignees from step_details[<row name>]
# A shot with inherit_steps (default) also carries the rows of its sequence that it does
# not override by name, like the front's effective rows (Production/tracking.ts).
# Asset names are looked up without their type: FLUX name tokens are project-wide
# (tokens.json name -> type), so a name is unique.

from __future__ import annotations

from flux_contracts import Entity, EntityRef, Project, Task, assignee_matches, make_key

from features.production import api as production_store
from utils.project_utils import list_projects

ASSET = make_key("entity", "asset")
SEQUENCE = make_key("entity", "sequence")
SHOT = make_key("entity", "shot")


def _token(raw: object) -> str | None:
    text = str(raw or "").strip().lower()
    return text or None


def _status(raw: object) -> str | None:
    # Statuses are upper-case codes (TODO, WIP, RTK, APPROVED), not token values.
    text = str(raw or "").strip().upper()
    return text or None


class NativeEntities:
    """Entities over ``production_store.load_production`` (one load per call)."""

    def list_projects(self) -> list[Project]:
        return [Project(name=name, label=name) for name in list_projects()]

    def list_entities(
        self, project: str, kind: str | None = None, parent: EntityRef | None = None
    ) -> list[Entity]:
        return _entities(project, production_store.load_production(project), kind, parent)

    def get_entity(self, ref: EntityRef) -> Entity | None:
        data = production_store.load_production(ref.project)
        raw = _find(data, ref)
        if raw is None:
            return None
        if ref.kind == ASSET:
            return self._asset(ref.project, raw)
        if ref.kind == SEQUENCE:
            return self._sequence(ref.project, raw)
        return self._shot(ref.project, raw, _find(data, ref.parent))

    def list_tasks(self, ref: EntityRef) -> list[Task]:
        data = production_store.load_production(ref.project)
        return _tasks_of(data, ref, _find(data, ref))

    def list_project_tasks(
        self, project: str, assignee: str | None = None, kind: str | None = None
    ) -> list[Task]:
        """One production.json load for the whole project (list_tasks loads per entity)."""
        data = production_store.load_production(project)
        found: list[Task] = []
        for entity in _entities(project, data, kind):
            found += _tasks_of(data, entity.ref, _find(data, entity.ref))
        if assignee is not None:
            found = [t for t in found if assignee_matches(t, assignee)]
        return found

    # ── builders ──────────────────────────────────────────────────────────────

    @staticmethod
    def _asset(project: str, raw: dict) -> Entity:
        type_ = _token(raw.get("type"))
        return Entity(
            ref=EntityRef(project, ASSET, raw["name"]),
            id=str(raw.get("id") or ""),
            type=make_key("type", type_) if type_ else None,
            attributes={"order": raw.get("order", 0), "group_id": raw.get("group_id"),
                        "origin": raw.get("origin", "")},
        )

    @staticmethod
    def _sequence(project: str, raw: dict) -> Entity:
        return Entity(
            ref=EntityRef(project, SEQUENCE, raw["name"]),
            id=str(raw.get("id") or ""),
            attributes={"order": raw.get("order", 0), "origin": raw.get("origin", ""),
                        "label": raw.get("label", "")},
        )

    @staticmethod
    def _shot(project: str, raw: dict, seq: dict | None) -> Entity:
        parent = EntityRef(project, SEQUENCE, seq["name"]) if seq else None
        return Entity(
            ref=EntityRef(project, SHOT, raw["name"], parent),
            id=str(raw.get("id") or ""),
            attributes={"order": raw.get("order", 0), "origin": raw.get("origin", ""),
                        "label": raw.get("label", ""),
                        "inherit_steps": raw.get("inherit_steps", True)},
        )


def _entities(project: str, data: dict, kind: str | None = None,
              parent: EntityRef | None = None) -> list[Entity]:
    found: list[Entity] = []
    if kind in (None, ASSET) and parent is None:
        found += [NativeEntities._asset(project, a) for a in data["assets"] if a.get("name")]
    if kind in (None, SEQUENCE) and parent is None:
        found += [NativeEntities._sequence(project, s) for s in data["sequences"] if s.get("name")]
    if kind in (None, SHOT):
        seqs = {s.get("id"): s for s in data["sequences"]}
        for shot in data["shots"]:
            seq = seqs.get(shot.get("seq_id"))
            if not shot.get("name") or seq is None or not seq.get("name"):
                continue
            entity = NativeEntities._shot(project, shot, seq)
            if parent is None or entity.ref.parent == parent:
                found.append(entity)
    return found


def _tasks_of(data: dict, ref: EntityRef, raw: dict | None) -> list[Task]:
    """Tasks (planning rows) of the store entry *raw* of *ref*; a shot adds the
    inherited sequence rows."""
    if raw is None:
        return []
    tasks = [_task(ref, raw, t, inherited=False) for t in raw.get("steps", [])]
    if ref.kind == SHOT and raw.get("inherit_steps", True):
        seq = _find(data, ref.parent)
        own = {t.name for t in tasks if t is not None}
        tasks += [
            _task(ref, raw, t, inherited=True)
            for t in (seq or {}).get("steps", [])
            if _token(t.get("name")) and _token(t.get("name")) not in own
        ]
    return [t for t in tasks if t is not None]


def _find(data: dict, ref: EntityRef | None) -> dict | None:
    """Raw store entry of *ref*, None when absent."""
    if ref is None:
        return None
    name = ref.name.lower()
    if ref.kind == ASSET:
        return next((a for a in data["assets"] if str(a.get("name", "")).lower() == name), None)
    if ref.kind == SEQUENCE:
        if ref.parent is not None:
            return None  # FLUX has no episodes: a sequence of an episode is not here
        return next((s for s in data["sequences"] if str(s.get("name", "")).lower() == name), None)
    if ref.kind == SHOT:
        seq = _find(data, ref.parent)
        if seq is None:
            return None
        return next((s for s in data["shots"]
                     if s.get("seq_id") == seq.get("id") and str(s.get("name", "")).lower() == name),
                    None)
    return None


def _assignees(stored: object) -> tuple[str, ...]:
    """step_details[*].assignee is one comma-separated string ("ALICE, BOB"), as the
    front's assigneeList and notify/events._assignees read it."""
    return tuple(a.strip() for a in str(stored or "").split(",") if a.strip())


def _task(ref: EntityRef, entity: dict, raw: dict, inherited: bool) -> Task | None:
    name = _token(raw.get("name"))
    if name is None:
        return None
    # Review data stays on the entity that owns it: an inherited sequence row reads the
    # shot's own detail, never the sequence's.
    detail = (entity.get("step_details") or {}).get(name) or {}
    status = _status(detail.get("status"))
    steps = tuple(make_key("step", tok) for tok in
                  (_token(t) for t in raw.get("step_tokens", [])) if tok)
    return Task(
        entity=ref,
        name=name,
        steps=steps,
        id=str(raw.get("id") or ""),
        order=int(raw.get("order", 0) or 0),
        status=make_key("status", status) if status else None,
        assignees=_assignees(detail.get("assignee")),
        attributes={"known_tasks": tuple(raw.get("known_tasks", [])),
                    "origin": raw.get("origin", ""), "inherited": inherited},
    )

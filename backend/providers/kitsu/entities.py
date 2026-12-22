# Kitsu Entities provider: the flux_contracts Entities view of a Zou project. Read only.
#
# Mapping (bricks milestone 1, step 7):
#   project            -> Project(name = Kitsu project name)
#   asset              -> EntityRef("entity:asset", name), type = class key of its asset type
#   episode            -> EntityRef("entity:episode", name) (series projects only)
#   sequence           -> EntityRef("entity:sequence", name, parent=<episode>) via its
#                         parent_id; no parent in a project without episodes
#   shot               -> EntityRef("entity:shot", name, parent=<sequence>), via parent_id
#   task               -> Task(name = task type name [+ "/" + task name unless "main"],
#                         steps = (step key of its type,), status key, order = type priority)
# Assignees: each person's desktop_login, else full name, in Kitsu's order.
# Names are matched case-insensitively, like the native provider. The parent is part of
# the address: a sequence ref without parent does not find a sequence of an episode.

from __future__ import annotations

from typing import cast

from flux_contracts import Entity, EntityRef, Project, Task, assignee_matches, make_key

from .client import KitsuClient, Row
from .vocab import KitsuVocab

ASSET = make_key("entity", "asset")
EPISODE = make_key("entity", "episode")
SEQUENCE = make_key("entity", "sequence")
SHOT = make_key("entity", "shot")

_MAIN_TASK_NAMES = ("", "main")


def rows_by_id(rows: list[Row]) -> dict[str, Row]:
    return {str(r["id"]): r for r in rows if r.get("id")}


def same_name(a: object, b: str) -> bool:
    return str(a or "").casefold() == b.casefold()


def person_name(person: Row) -> str:
    login = str(person.get("desktop_login") or "").strip()
    if login:
        return login
    first = str(person.get("first_name") or "").strip()
    last = str(person.get("last_name") or "").strip()
    return f"{first} {last}".strip() or str(person.get("id"))


def _first_named(rows: list[Row], name: str) -> Row | None:
    for row in rows:
        if same_name(row.get("name"), name):
            return row
    return None


class KitsuEntities:
    """Entities over the Zou REST API (one cached GET per collection, see KitsuClient)."""

    def __init__(self, client: KitsuClient, vocab: KitsuVocab | None = None) -> None:
        self.client = client
        self.vocab = vocab or KitsuVocab()

    # ── contract ──────────────────────────────────────────────────────────────

    def list_projects(self) -> list[Project]:
        return [
            Project(name=p["name"], label=p["name"]) for p in self.client.get_list("data/projects") if p.get("name")
        ]

    def list_entities(self, project: str, kind: str | None = None, parent: EntityRef | None = None) -> list[Entity]:
        pid = self._project_id(project)
        if pid is None:
            return []
        found: list[Entity] = []
        if kind in (None, ASSET) and parent is None:
            found += [self._asset(project, a) for a in self._assets(pid)]
        if kind in (None, EPISODE) and parent is None:
            found += [self._episode(project, e) for e in self._episodes(pid)]
        if kind in (None, SEQUENCE):
            episodes = rows_by_id(self._episodes(pid))
            for seq in self._sequences(pid):
                entity = self._sequence(project, seq, episodes)
                if parent is None or entity.ref.parent == parent:
                    found.append(entity)
        if kind in (None, SHOT):
            episodes = rows_by_id(self._episodes(pid))
            seqs = rows_by_id(self._sequences(pid))
            for shot in self._shots(pid):
                seq = seqs.get(str(shot.get("parent_id") or shot.get("sequence_id") or ""))
                if seq is None:
                    continue
                entity = self._shot(project, shot, self._sequence(project, seq, episodes).ref)
                if parent is None or entity.ref.parent == parent:
                    found.append(entity)
        return found

    def get_entity(self, ref: EntityRef) -> Entity | None:
        raw = self._find(ref)
        if raw is None:
            return None
        if ref.kind == ASSET:
            return self._asset(ref.project, raw)
        if ref.kind == EPISODE:
            return self._episode(ref.project, raw)
        if ref.kind == SEQUENCE:
            return self._sequence(ref.project, raw, rows_by_id(self._episodes(self._pid(ref))))
        # _find matched the whole parent chain; rebuild it with Kitsu's own names.
        parent = cast("Entity", self.get_entity(cast("EntityRef", ref.parent)))
        return self._shot(ref.project, raw, parent.ref)

    def list_tasks(self, ref: EntityRef) -> list[Task]:
        raw = self._find(ref)
        if raw is None:
            return []
        collection = "assets" if ref.kind == ASSET else "shots" if ref.kind == SHOT else None
        if collection is None:
            # Sequence tasks exist in Kitsu but have no stable read path in the fetched
            # gazu source; left empty until checked against a live Zou.
            return []
        types = rows_by_id(self.client.get_list("data/task-types"))
        statuses = rows_by_id(self.client.get_list("data/task-status"))
        persons = rows_by_id(self.client.get_list("data/persons"))
        # relations=true: without it Zou leaves the assignees out of task rows.
        rows = self.client.get_list(f"data/{collection}/{raw['id']}/tasks?relations=true")
        tasks: list[Task] = []
        for row in rows:
            task = self._task(ref, row, types, statuses, persons)
            if task is not None:
                tasks.append(task)
        return sorted(tasks, key=lambda t: (t.order, t.name))

    def list_project_tasks(self, project: str, assignee: str | None = None, kind: str | None = None) -> list[Task]:
        """One Kitsu read for the whole project (``data/tasks?project_id=``, checked on a
        local Zou 2026-11-30), each task attached to its asset or shot by ``entity_id``. Tasks of other entities
        (sequences, edits...) are left out, as ``list_tasks`` leaves them out."""
        pid = self._project_id(project)
        if pid is None:
            return []
        owners: dict[str | None, EntityRef] = {}
        for entity in self.list_entities(project):
            if entity.ref.kind in (ASSET, SHOT) and kind in (None, entity.ref.kind):
                owners[entity.id] = entity.ref
        types = rows_by_id(self.client.get_list("data/task-types"))
        statuses = rows_by_id(self.client.get_list("data/task-status"))
        persons = rows_by_id(self.client.get_list("data/persons"))
        found: list[Task] = []
        for raw in self.client.get_list(f"data/tasks?project_id={pid}&relations=true"):
            ref = owners.get(str(raw.get("entity_id") or ""))
            task = self._task(ref, raw, types, statuses, persons) if ref else None
            if task is not None and (assignee is None or assignee_matches(task, assignee)):
                found.append(task)
        return found

    # ── Kitsu reads ───────────────────────────────────────────────────────────

    def _project_id(self, project: str) -> str | None:
        row = _first_named(self.client.get_list("data/projects"), project)
        return str(row["id"]) if row and row.get("id") else None

    def _assets(self, pid: str) -> list[Row]:
        return [a for a in self.client.get_list(f"data/projects/{pid}/assets") if a.get("name")]

    def _pid(self, ref: EntityRef) -> str:
        return self._project_id(ref.project) or ""

    def _episodes(self, pid: str) -> list[Row]:
        return [e for e in self.client.get_list(f"data/projects/{pid}/episodes") if e.get("name")]

    def _sequences(self, pid: str) -> list[Row]:
        return [s for s in self.client.get_list(f"data/projects/{pid}/sequences") if s.get("name")]

    def _shots(self, pid: str) -> list[Row]:
        return [s for s in self.client.get_list(f"data/projects/{pid}/shots") if s.get("name")]

    def _find(self, ref: EntityRef | None) -> Row | None:
        if ref is None:
            return None
        pid = self._project_id(ref.project)
        if pid is None:
            return None
        if ref.kind == ASSET:
            return _first_named(self._assets(pid), ref.name)
        if ref.kind == EPISODE:
            return _first_named(self._episodes(pid), ref.name)
        if ref.kind == SEQUENCE:
            if ref.parent is not None and ref.parent.kind != EPISODE:
                return None
            episode = self._find(ref.parent) if ref.parent is not None else None
            if ref.parent is not None and episode is None:
                return None
            want = str(episode["id"]) if episode else ""
            for row in self._sequences(pid):
                in_episode = str(row.get("parent_id") or row.get("episode_id") or "") == want
                if same_name(row["name"], ref.name) and in_episode:
                    return row
            return None
        if ref.kind == SHOT:
            seq = self._find(ref.parent)
            if seq is None:
                return None
            for row in self._shots(pid):
                in_sequence = str(row.get("parent_id") or row.get("sequence_id")) == str(seq["id"])
                if in_sequence and same_name(row["name"], ref.name):
                    return row
        return None

    # ── builders ──────────────────────────────────────────────────────────────

    def _asset(self, project: str, raw: Row) -> Entity:
        types = rows_by_id(self.client.get_list("data/asset-types"))
        asset_type = types.get(str(raw.get("entity_type_id") or ""))
        return Entity(
            ref=EntityRef(project, ASSET, raw["name"]),
            id=str(raw.get("id") or ""),
            type=self.vocab.key("type", asset_type) if asset_type else None,
            attributes={"description": raw.get("description") or "", "data": raw.get("data") or {}},
        )

    @staticmethod
    def _episode(project: str, raw: Row) -> Entity:
        return Entity(
            ref=EntityRef(project, EPISODE, raw["name"]),
            id=str(raw.get("id") or ""),
            attributes={"description": raw.get("description") or ""},
        )

    @staticmethod
    def _sequence(project: str, raw: Row, episodes: dict[str, Row]) -> Entity:
        episode = episodes.get(str(raw.get("parent_id") or raw.get("episode_id") or ""))
        parent = EntityRef(project, EPISODE, episode["name"]) if episode else None
        return Entity(
            ref=EntityRef(project, SEQUENCE, raw["name"], parent),
            id=str(raw.get("id") or ""),
            attributes={"description": raw.get("description") or ""},
        )

    @staticmethod
    def _shot(project: str, raw: Row, parent: EntityRef | None) -> Entity:
        return Entity(
            ref=EntityRef(project, SHOT, raw["name"], parent),
            id=str(raw.get("id") or ""),
            attributes={
                "description": raw.get("description") or "",
                "nb_frames": raw.get("nb_frames"),
                "data": raw.get("data") or {},
            },
        )

    def _task(
        self, ref: EntityRef, raw: Row, types: dict[str, Row], statuses: dict[str, Row], persons: dict[str, Row]
    ) -> Task | None:
        task_type = types.get(str(raw.get("task_type_id") or ""))
        if task_type is None:
            return None
        step = self.vocab.key("step", task_type)
        status_row = statuses.get(str(raw.get("task_status_id") or ""))
        status = self.vocab.key("status", status_row) if status_row else None
        own = str(raw.get("name") or "").strip()
        name = str(task_type.get("name") or step)
        if own.casefold() not in _MAIN_TASK_NAMES:
            name = f"{name}/{own}"
        assignees: list[str] = []
        for person in cast("list[object]", raw.get("assignees") or []):
            if not person:
                continue
            known = persons.get(str(person))
            assignees.append(person_name(known) if known is not None else str(person))
        return Task(
            entity=ref,
            name=name,
            steps=(step,) if step else (),
            id=str(raw.get("id") or ""),
            order=int(task_type.get("priority") or 0),
            status=status,
            assignees=tuple(assignees),
        )

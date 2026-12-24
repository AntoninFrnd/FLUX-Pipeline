"""Show, lock and unlock the live version of a task: what the /locations routes and `flux live` both call.

The address is the one of the Locations contract (entity + traits, no format: a lock covers every format of the task).
The files are always in the publish store of FLUX; who works on the task comes from the project's own provider.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from core import config
from core.publish_store import live_lock
from features.roles import api as roles
from features.usd import api as usd_api
from flux_contracts import EntityRef, Task, Traits, assignee_matches, make_key, resolve_person
from flux_naming.naming import parse_filename

from providers import registry
from providers.native import NativeLocations


class NotPublishedError(LookupError):
    """Nothing is published at this address."""


@dataclass(frozen=True)
class LiveVersion(live_lock.LiveState):
    """The live version of a task, and whether the active user may lock it."""

    can_lock: bool
    warnings: list[str] = field(default_factory=list[str])
    """Why the assembled asset did not follow the change that was just made, empty when it did."""


def show(ref: EntityRef, traits: Traits) -> LiveVersion:
    """The live version at this address; NotPublishedError when there is none."""
    folder, base = _publish_folder(ref, traits)
    return _read(ref, folder, base, _may_lock(ref, base))


def lock(ref: EntityRef, traits: Traits, version: str, reason: str, *, accept_missing: bool = False) -> LiveVersion:
    """Keep live on *version*, as the active user.

    Raises NotPublishedError, RoleError, and what `live_lock.lock_live` raises.
    """
    folder, base = _folder_to_change(ref, traits)
    live_lock.lock_live(folder, base, version, by=_active_user(), reason=reason, accept_missing=accept_missing)
    return _update_readers(folder, base, _read(ref, folder, base, can_lock=True))


def unlock(ref: EntityRef, traits: Traits) -> LiveVersion:
    """Put live back on the newest version, as the active user. Raises NotPublishedError, RoleError, OSError."""
    folder, base = _folder_to_change(ref, traits)
    live_lock.unlock_live(folder, base, by=_active_user())
    return _update_readers(folder, base, _read(ref, folder, base, can_lock=True))


def to_json(live: LiveVersion) -> dict[str, Any]:
    """The answer of the routes and of the command line."""
    answer = asdict(live)
    if live.lock is not None:
        del answer["lock"]["version"]  # already the version of the answer
    return answer


def _folder_to_change(ref: EntityRef, traits: Traits) -> tuple[Path, str]:
    folder, base = _publish_folder(ref, traits)
    _read(ref, folder, base, can_lock=False)
    if not _may_lock(ref, base):
        raise roles.RoleError(
            f"Seuls l'artiste de la tâche, un lead ou un superviseur de {ref.project} changent la version live"
        )
    return folder, base


def _update_readers(folder: Path, base: str, live: LiveVersion) -> LiveVersion:
    """Assemble what reads *base* (asset, decor, shots) on the version that live now gives.

    The change of live stands even when this fails.
    """
    if usd_api.USD_FORMAT not in live.formats:
        return live
    report, problem = usd_api.follow_publish(folder, base)
    if problem:
        return replace(live, warnings=[f"L'USD n'a pas été assemblé : {problem}"])
    if report is None:
        return live

    if not report.files:
        reasons = [finding.message for finding in report.findings]
        return replace(live, warnings=[f"L'USD n'a pas été assemblé : {'; '.join(reasons)}"])
    waiting = [f"{finding.code}: {finding.message}" for finding in report.findings if finding.level == "blocking"]
    return replace(live, warnings=[f"L'USD assemblé garde ses versions d'avant : {reason}" for reason in waiting])


def _publish_folder(ref: EntityRef, traits: Traits) -> tuple[Path, str]:
    target = NativeLocations().publish_folder(ref, traits)
    if target is None:
        raise NotPublishedError(f"Rien de publié pour {ref.name}")
    return target


def _read(ref: EntityRef, folder: Path, base: str, can_lock: bool) -> LiveVersion:
    state = live_lock.read_state(folder, base)
    if state is None:
        raise NotPublishedError(f"Rien de publié pour {ref.name}")
    return LiveVersion(state.version, state.newest, state.lock, state.formats, can_lock)


# ── Who may lock ───────────────────────────────────────────────────────────────


def _may_lock(ref: EntityRef, base: str) -> bool:
    if not roles.may_act(ref.project):
        return False
    return roles.is_lead(ref.project) or _works_on(ref, base)


def _works_on(ref: EntityRef, base: str) -> bool:
    """True when the active user is assigned to the task published as *base*."""
    providers = registry.bundle_for(ref.project)
    person = resolve_person(providers.persons.list_persons(ref.project), _active_user())
    who = person.key if person else _active_user()
    tasks = _tasks_of(providers.entities.list_tasks(ref), base)
    return any(assignee_matches(task, who) for task in tasks)


def _tasks_of(tasks: list[Task], base: str) -> list[Task]:
    """The planned tasks behind the publish *base*: the ones that name its task, else all those of its step.

    Production may call "model" what the files call "modeling".
    """
    published = parse_filename(f"{base}.usd") or {}
    step = make_key("step", str(published["step"]))
    of_step = [task for task in tasks if step in task.steps]
    published_task = str(published["task"])
    named = [task for task in of_step if _names(task, published_task)]
    return named or of_step


def _names(task: Task, published_task: str) -> bool:
    known = task.attributes.get("known_tasks")
    return task.name == published_task or (isinstance(known, tuple) and published_task in known)


def _active_user() -> str:
    return config.get_current_user() or ""

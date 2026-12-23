"""A notify event and its one-line text, and the task / retake events read from a production diff. Pure, no I/O.

Stable format (the future Flows event.notify node plugs here, ADR 0062):
    {"type": mention | task | retake | calendar | publish, "project": str, "author": str, "entity": str,
     "detail": str, "recipients": [str], "at": float, "text": str,
     "ref": {"id": entity id, "task": step_details key}}   (task / retake only: the DM buttons act on it, ADR 0091)
entity = "seq/shot", "type/name" (ADR 0097 token values), "chat" or a date span; detail = the step detail key
("step" or "step|task") or the calendar answer; text = the chat message or the calendar title, shown only when the
project allows it (include_text, ADR 0072). Never a path.
"""

from __future__ import annotations

import time
from collections.abc import Sequence

from flux_runtime.json_files import JsonEntry

from flux_notify.core.json_shapes import entries, entry

EVENT_TYPES = ("mention", "task", "retake", "calendar", "publish")
# Sent at once since 2026-10-30; the other types wait for the project's digest delay.
IMMEDIATE = frozenset({"mention", "task", "retake"})
# One event's text in a notification (a digest holds up to 15).
TEXT_MAX = 300

_CALENDAR_WORDS = {
    "proposal": "te propose un creneau",
    "accept": "a accepte ton creneau",
    "postpone": "a decale ton creneau",
    "decline": "a refuse ton creneau",
}


def make_event(
    type_: str,
    project: str,
    author: str,
    entity: str = "",
    detail: str = "",
    recipients: Sequence[str] = (),
    at: float | None = None,
    text: str = "",
    ref: JsonEntry | None = None,
) -> JsonEntry:
    """A new event; raises ValueError on an unknown type."""
    if type_ not in EVENT_TYPES:
        raise ValueError(f"unknown notify event type: {type_}")
    event: JsonEntry = {
        "type": type_,
        "project": project or "",
        "author": (author or "").upper(),
        "entity": entity or "",
        "detail": detail or "",
        "recipients": list(recipients),
        "at": time.time() if at is None else at,
        "text": clip(text),
    }
    if ref:
        event["ref"] = {"id": str(ref.get("id") or ""), "task": str(ref.get("task") or "")}
    return event


def clip(text: object) -> str:
    """*text* on one line (a digest stays readable), at most TEXT_MAX characters."""
    line = " ".join(str(text or "").split())
    return line if len(line) <= TEXT_MAX else line[: TEXT_MAX - 3] + "..."


def format_text(event: JsonEntry, include_project: bool = False, include_text: bool = False) -> str:
    """One line: type + entity + author, plus the message, retake or calendar text when *include_text*.

    Example: 'Retake SQ010/SH010 ANIM par TOM'.
    """
    kind = event.get("type")
    who = event.get("author") or "?"
    entity = event.get("entity", "")
    detail = event.get("detail", "")
    body = event.get("text", "") if include_text else ""

    if kind == "mention":
        text = f"{who} dans le chat : {body}" if body else f"Mention par {who} dans le chat"
    elif kind == "retake":
        text = f"Retake {entity} {detail} par {who}".replace("  ", " ")
        if body:
            text += f" : {body}"
    elif kind == "task":
        text = f"Tache {entity} {detail} assignee par {who}".replace("  ", " ")
    elif kind == "calendar":
        text = f"{who} {_CALENDAR_WORDS.get(str(detail), 'calendrier')}"
        if body:
            text += f" : {body}"
        if entity:
            text += f" ({entity})"
    elif kind == "publish":
        text = f"Publish {entity} {detail} par {who}".replace("  ", " ")
    else:
        text = f"{kind} par {who}"

    if include_project and event.get("project"):
        text = f"[{event['project']}] {text}"
    return text


def format_digest(
    events: Sequence[JsonEntry], include_project: bool = False, max_lines: int = 15, include_text: bool = False
) -> str:
    """Several events for one person in one message; the overflow is counted."""
    if len(events) == 1:
        return format_text(events[0], include_project, include_text)
    lines = [f"{len(events)} notifications FLUX"]
    for event in events[:max_lines]:
        lines.append(f"- {format_text(event, include_project, include_text)}")
    if len(events) > max_lines:
        lines.append(f"- et {len(events) - max_lines} autres")
    return "\n".join(lines)


# ── production diff (task / retake events) ────────────────────────────────────
# The front saves the whole production.json (PUT /production): an assignment or a new retake is only visible as a
# difference between the stored and the saved document.


def production_changes(previous: JsonEntry, new: JsonEntry, *, project: str, author: str) -> list[JsonEntry]:
    """Task events (new assignee on a task) and retake events (new retake).

    A retake goes to the task's assignees; on a parent task without one, to the assignees of its subtasks, like the
    home "Tes retakes". Recipients are raw names: the dispatcher resolves aliases and drops the author. Each event
    carries a ref (entity id + detail key) for the DM buttons.
    """
    before = _entities(previous or {})
    events: list[JsonEntry] = []
    for entity_id, (label, entity) in _entities(new or {}).items():
        old_details = entry(before.get(entity_id, ("", {}))[1].get("step_details"))
        details = entry(entity.get("step_details"))
        for task, value in details.items():
            detail = entry(value)
            if not detail and not isinstance(value, dict):
                continue
            old = entry(old_details.get(task))
            ref = {"id": entity_id, "task": str(task)}

            added = [name for name in _assignees(detail) if name not in _assignees(old)]
            if added:
                events.append(make_event("task", project, author, label, str(task), added, ref=ref))

            retake = _new_retake(old, detail)
            if retake is not None:
                who = _assignees(detail) or _subtask_assignees(details, str(task))
                if who:
                    text = str(retake.get("text") or "")
                    events.append(make_event("retake", project, author, label, str(task), who, text=text, ref=ref))
    return events


def entity_labels(production: JsonEntry) -> dict[str, tuple[str, JsonEntry]]:
    """{entity id: (label, entity)} of every shot and asset: label "seq/shot" or "type/name"."""
    return _entities(production)


def _entities(production: JsonEntry) -> dict[str, tuple[str, JsonEntry]]:
    sequences: dict[object, str] = {}
    for sequence in entries(production.get("sequences")):
        sequences[sequence.get("id")] = str(sequence.get("name", ""))

    found: dict[str, tuple[str, JsonEntry]] = {}
    for shot in entries(production.get("shots")):
        if shot.get("id"):
            found[shot["id"]] = (f"{sequences.get(shot.get('seq_id'), '')}/{shot.get('name', '')}", shot)
    for asset in entries(production.get("assets")):
        if asset.get("id"):
            found[asset["id"]] = (f"{asset.get('type', '')}/{asset.get('name', '')}", asset)
    return found


def _assignees(detail: JsonEntry) -> list[str]:
    names: list[str] = []
    for part in str(detail.get("assignee") or "").split(","):
        name = part.strip()
        if name:
            names.append(name.upper())
    return names


def _subtask_assignees(details: JsonEntry, task: str) -> list[str]:
    """Assignees of the subtasks of a parent *task* ("step" -> every "step|..." key)."""
    if "|" in task:
        return []
    prefix = f"{task}|"
    names: set[str] = set()
    for key, detail in details.items():
        if str(key).startswith(prefix):
            names.update(_assignees(entry(detail)))
    return sorted(names)


def _new_retake(old: JsonEntry, detail: JsonEntry) -> JsonEntry | None:
    """The new retake of a task, by id: a "retakes" record (old store) or a comment marked retake (task panel)."""
    for field in ("retakes", "comments"):
        old_ids = {row.get("id") for row in entries(old.get(field))}
        for row in entries(detail.get(field)):
            if not row.get("id") or row["id"] in old_ids:
                continue
            if field == "retakes" or row.get("kind") == "retake":
                return row
    return None

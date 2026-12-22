"""Flows node pack of the calendar (ADR 0100 point 2): FindPublishes lists the publishes of a date range.

Flows loads this module when the host names it (``registry.use_packs``). The node reads the pipe's journal
through the same rules as the calendar's publish band, then filters the publishes by soft, type, file name and
artist.

What only the pipe knows is plugged by the host with ``use_calendar``: the publish journal with its archives, and
the expansion of the portable folder tokens stored in the journal. Alone, the pack has no journal: the node says
so instead of inventing one. This is the only module of the brick that imports Flows: the node registry, the node
contract and the pattern matcher. The node id stays ``flux.find_publishes`` (saved flows keep working).
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any, Protocol

from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.flux import publish_record  # the publish record is shared with the other publish nodes
from flux_flows.nodes.registry import flow_node, port
from flux_flows.patterns import PatternError, mask

from flux_calendar.core.ports import Event

ERROR_INVALID = "E_PARAM_INVALID"

Values = dict[str, Any]
Record = dict[str, Any]


class CalendarHost(Protocol):
    """What the pipe plugs into the calendar nodes."""

    def publishes_between(self, project: str, start: str, end: str) -> list[Event]:
        """Publishes of *project* from *start* to *end* (YYYY-MM-DD), oldest first; ValueError on bad dates."""
        ...

    def expand_folder(self, text: str) -> str:
        """The folder a journal entry stores (a portable token path) as a path of this machine."""
        ...


_host: CalendarHost | None = None


def use_calendar(host: CalendarHost) -> None:
    """Plug the host's calendar."""
    global _host
    _host = host


_OPT_EXEC = port(
    "exec",
    "exec",
    "Optionnel : relie, la lecture se fait a cet endroit du flow",
    "Optional: linked, the read runs at this point of the flow",
)
_OPT_THEN = port("then", "exec", "Suite (si exec est relie)", "Next step (when exec is linked)")
_PROJECT = port("project", "str", "Projet (vide : celui du flow)", "Project (empty: the flow's one)", "DEMO")


# -- FindPublishes ----------------------------------------------------------------------------------


@flow_node(
    "flux.find_publishes",
    "FindPublishes",
    icon="PackageSearch",
    inputs=[_OPT_EXEC, _PROJECT],
    outputs=[
        _OPT_THEN,
        port(
            "items", "list[publish]", "Publishs trouves, du plus ancien au plus recent", "Publishes found, oldest first"
        ),
        port("count", "int", "Nombre de publishs", "Number of publishes", 3),
        port("first", "publish", "Premier publish (vide si aucun)", "First publish (empty when none)"),
    ],
    params=[
        port(
            "date",
            "str",
            "Jour : today, yesterday ou AAAA-MM-JJ",
            "Day: today, yesterday or YYYY-MM-DD",
            "today",
            default="today",
        ),
        port(
            "date_to",
            "str",
            "Dernier jour de la plage (vide : le meme jour)",
            "Last day of the range (empty: the same day)",
            "2026-10-23",
        ),
        port(
            "soft",
            "pattern",
            "Logiciels (maya, houdini...) ; une image ou video est gardee",
            "Softs (maya, houdini...); an image or video is kept",
            "maya houdini",
        ),
        port(
            "type",
            "pattern",
            "Types : scene, usd, cache, texture, image, video, capture",
            "Types: scene, usd, cache, texture, image, video, capture",
            "capture",
        ),
        port("name", "pattern", "Motif sur le nom du fichier", "Pattern on the file name", "*_anim_* ^*_tmp*"),
        port("user", "pattern", "Motif sur l'artiste", "Pattern on the artist", "ADAM*"),
    ],
    shelf=41,
    aliases=["publishs", "playblast", "daily", "recherche publish"],
    doc_fr=(
        "Liste les publishs du projet sur une date ou une plage, filtres par logiciel, type, nom ou "
        "artiste. Soft, type et version sont deduits du nom et de l'extension. Lecture."
    ),
    doc_en=(
        "Lists the project publishes on a day or a range, filtered by soft, type, name or artist. "
        "Soft, type and version come from the name and the extension. Read only."
    ),
)
def find_publishes(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """The publishes of the project between two days, filtered, oldest first."""
    if _host is None:
        raise NodeError("Pas de journal de publishs : l'hote FLUX n'a pas branche le calendrier")

    project = _project_name(ctx, inputs.get("project"))
    start = _day(params.get("date"), "date", date.today())
    end = _day(params.get("date_to"), "date_to", start)

    try:
        events = _host.publishes_between(project, start.isoformat(), end.isoformat())
    except ValueError as exc:
        raise NodeError(f"Plage de dates : {exc}", code=ERROR_INVALID) from None

    records = [_record_of(_host, event) for event in events]
    items = _keep_publishes(records, params)
    return {"items": items, "count": len(items), "first": items[0] if items else None}


def _project_name(ctx: NodeContext, value: object) -> str:
    """The project asked, the run's project when empty."""
    name = _text(value) or _text((ctx.context or {}).get("project"))
    if not name:
        raise NodeError("Pas de projet : relie `project` ou lance le flow dans un projet")
    return name


def _day(value: object, what: str, default: date) -> date:
    text = _text(value).lower()
    if not text:
        return default
    if text == "today":
        return date.today()
    if text == "yesterday":
        return date.today() - timedelta(days=1)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        raise NodeError(
            f"{what} : date attendue (today, yesterday ou AAAA-MM-JJ), recu `{value}`", code=ERROR_INVALID
        ) from None


def _record_of(host: CalendarHost, event: Event) -> Record:
    """The ``publish`` record of a journal event: its file in the folder the journal stored."""
    folder = _folder_of(host, event.get("dest_folder"))
    file = _text(event.get("file"))
    path = folder / file if folder is not None else Path(file)
    return publish_record(
        path, id=event.get("id"), user=event.get("user"), date=event.get("date"), time=event.get("time")
    )


def _folder_of(host: CalendarHost, raw: object) -> Path | None:
    text = _text(raw)
    if not text:
        return None
    try:
        return Path(host.expand_folder(text))
    except Exception:  # noqa: BLE001 - no FLUX_ROOT: keep the stored value
        return Path(text)


def _keep_publishes(records: list[Record], params: Values) -> list[Record]:
    # An image or a video has no known soft (the journal does not keep it): the soft filter keeps it,
    # else "playblasts Maya et Houdini" finds nothing.
    soft_ok = _mask(params.get("soft"), [r["soft"] for r in records], "soft")
    keep: list[bool] = []
    for record, soft_matches in zip(records, soft_ok, strict=True):
        keep.append(soft_matches or (not record["soft"] and "capture" in _type_tags(record)))

    if _text(params.get("type")):
        type_pattern = params.get("type")
        type_keep: list[bool] = []
        for kept, record in zip(keep, records, strict=True):
            type_keep.append(kept and any(_mask(type_pattern, _type_tags(record), "type")))
        keep = type_keep

    names = _mask(params.get("name"), [r["file"] for r in records], "name")
    users = _mask(params.get("user"), [r["user"] for r in records], "user")
    matching: list[Record] = []
    for record, kept, name_ok, user_ok in zip(records, keep, names, users, strict=True):
        if kept and name_ok and user_ok:
            matching.append(record)
    return matching


def _type_tags(record: Record) -> list[str]:
    kind = record.get("type") or "other"
    return [kind, "capture"] if kind in ("image", "video") else [kind]


def _mask(pattern: object, names: list[str], what: str) -> list[bool]:
    """Houdini style pattern over *names*; an empty filter means "no filter" (patterns.py keeps nothing)."""
    text = _text(pattern)
    if not text:
        return [True] * len(names)

    try:
        return mask(text, names)
    except PatternError as exc:
        raise NodeError(f"Motif `{what}` invalide : {exc.message}", code=ERROR_INVALID) from None


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()

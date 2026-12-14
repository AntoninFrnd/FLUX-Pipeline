"""Flows node pack of the activity (ADR 0100 point 2): Notify, Ping, LogActivity and TeamReply.

Flows loads this module when the host names it (``registry.use_packs``). Notify shows a toast in the FLUX
windows of the run and / or posts in the project Activity feed; Ping writes an @mention in the project
chat; LogActivity posts a feed event; TeamReply answers a Team chat command in its thread.

Where the feed and the chat live, who the artists are and who sees a restricted channel is the pipe's
business: the host plugs an ``ActivityHost`` with ``use_activity`` (the FLUX backend: its repository,
accounts and the Team channels). Alone, the pack has none: Notify still shows its toast, the other nodes
say no feed is plugged. This is the only module of the brick that imports Flows: the node registry, the
node contract, the path reading of the node values and the Team command author name. Node ids stay
``flux.*`` (saved flows keep working).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from flux_flows.nodes.common import as_path
from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.registry import flow_node, port
from flux_flows.team_commands import REPLY_NAME

from flux_activity.core.chat import Audience

ERROR_INVALID = "E_PARAM_INVALID"

NOTIFY_LEVELS = ("info", "warn", "error")
NOTIFY_WHERE = ("toast", "activity", "both")
# "publish" is left to the Publisher: the calendar reads it.
LOG_ACTIONS = ("update", "import", "error")

Values = dict[str, Any]

_EXEC = port("exec", "exec", required=True)
_EXITS = [
    port("then", "exec", "Suite si reussi", "Next step on success"),
    port("on_error", "exec", "Suite en cas d'erreur", "Next step on error"),
]


class ActivityHost(Protocol):
    """What only the pipe knows: its Activity feed, its chat, its artists and its channel rights."""

    def log_event(self, user: str, action: str, project: str, *, filename: str, dest_folder: Path | str | None) -> bool:
        """Append one event to the project feed; True when it was written."""
        ...

    def post_message(
        self,
        user: str,
        message: str,
        project: str,
        *,
        channel: str | None = None,
        reply_to: str | None = None,
        via: str | None = None,
        audience: Audience | None = None,
    ) -> str | None:
        """Post a message in the project chat; its id, None when it could not be written."""
        ...

    def users(self) -> list[str]:
        """The artists of the pipe, for the @mentions."""
        ...

    def channel_audience(self, project: str, channel: str) -> Audience | None:
        """Who may be mentioned in *channel*; None when everyone sees it."""
        ...


_host: ActivityHost | None = None


def use_activity(host: ActivityHost) -> None:
    """Plug the host's feed, chat, artists and channel rights."""
    global _host
    _host = host


# -- Notify -----------------------------------------------------------------------------------------


def _notify_args(inputs: Values, params: Values) -> tuple[str, str, str, str | None]:
    text = inputs.get("text")
    if text is None or str(text) == "":
        raise NodeError("Notify attend `text` : relie un lien ou saisis un texte")

    level = params.get("level") or "info"
    where = params.get("where") or "toast"
    if level not in NOTIFY_LEVELS:
        raise NodeError(f"Niveau inconnu '{level}' ({', '.join(NOTIFY_LEVELS)})")
    if where not in NOTIFY_WHERE:
        raise NodeError(f"Destination inconnue '{where}' ({', '.join(NOTIFY_WHERE)})")

    path = inputs.get("path")
    return str(text), level, where, (str(path) if path else None)


def _simulate_notify(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    text, _level, where, path = _notify_args(inputs, params)
    lines: list[Values] = []
    if where in ("toast", "both"):
        lines.append({"kind": "notify", "text_fr": f"afficherait : {text}"})
    if where in ("activity", "both"):
        lines.append({"kind": "activity", "text_fr": f"ecrirait dans le fil Activite : {text}", "path": path})
    return {"lines": lines, "outputs": {}}


@flow_node(
    "flux.notify",
    "Notify",
    icon="Bell",
    inputs=[
        port("exec", "exec", required=True),
        port("text", "str", "Message", "Message", "Daily copie", required=True),
        port("path", "path", "Chemin lie (optionnel)", "Related path (optional)"),
    ],
    outputs=[port("then", "exec"), port("on_error", "exec")],
    params=[
        port(
            "level", "str", "info, warn ou error", "info, warn or error", "info", default="info", choices=NOTIFY_LEVELS
        ),
        port(
            "where",
            "str",
            "toast, activity ou both",
            "toast, activity or both",
            "toast",
            default="toast",
            choices=NOTIFY_WHERE,
        ),
    ],
    effect=True,
    simulate=_simulate_notify,
    shelf=40,
    aliases=["toast", "message", "alerte", "notification", "prevenir", "envoyer", "notifier"],
    doc_fr="Affiche un message dans FLUX (toast, seulement dans les fenetres FLUX du poste qui execute) et / "
    "ou le poste dans le fil Activite du projet (vu par toute l'equipe : where activity ou both).",
    doc_en="Shows a message in FLUX (toast, only in the FLUX windows of the executing workstation) and / or "
    "posts it in the project Activity feed (seen by the whole team: where activity or both).",
)
def notify(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Toast in the run's FLUX windows and / or an event in the project feed."""
    text, level, where, path = _notify_args(inputs, params)
    if where in ("toast", "both"):
        ctx.notify(text, level, path)
    if where in ("activity", "both"):
        project = _run_project(ctx, "le fil Activite est celui d'un projet")
        if not _plugged_host().log_event(_run_user(ctx), "update", project, filename=text, dest_folder=path):
            raise NodeError("Le fil Activite n'a pas pu etre ecrit")
    return {}


# -- Ping -------------------------------------------------------------------------------------------


def _ping_args(ctx: NodeContext, inputs: Values) -> tuple[str, str, str]:
    user = _required_text(inputs.get("user"), "user").lstrip("@")
    text = _required_text(inputs.get("text"), "text")
    project = _run_project(ctx, "le chat est celui d'un projet")

    # The artist is written as the pipe spells it, whatever case was typed.
    known = {artist.lower(): artist for artist in _plugged_host().users()}
    if user.lower() not in known:
        hint = f" ({', '.join(sorted(known.values())[:8])})" if known else ""
        raise NodeError(f"Utilisateur inconnu `{user}`{hint}", code=ERROR_INVALID)
    return known[user.lower()], text, project


def _simulate_ping(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    user, text, _project = _ping_args(ctx, inputs)
    return {"lines": [_line("ping", f"pinguerait @{user} : {text}")], "outputs": {}}


@flow_node(
    "flux.ping",
    "Ping",
    icon="AtSign",
    inputs=[
        _EXEC,
        port("user", "str", "Artiste a pinguer", "Artist to ping", "ADAM", required=True),
        port("text", "str", "Message", "Message", "Le daily est pret", required=True),
    ],
    outputs=list(_EXITS),
    effect=True,
    simulate=_simulate_ping,
    shelf=49,
    aliases=["mention", "@", "chat", "prevenir"],
    doc_fr="Ecrit un message dans le chat du projet avec @artiste : il recoit une mention non lue.",
    doc_en="Writes a message in the project chat with @artist: they get an unread mention.",
)
def ping(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """An @mention of an artist in the project chat."""
    user, text, project = _ping_args(ctx, inputs)
    if _plugged_host().post_message(_run_user(ctx), f"@{user} {text}", project) is None:
        raise NodeError("Le message n'a pas pu etre ecrit dans le chat")
    return {}


# -- LogActivity ------------------------------------------------------------------------------------


def _log_args(ctx: NodeContext, inputs: Values, params: Values) -> tuple[str, str, Path | None, str]:
    text = _required_text(inputs.get("text"), "text")
    action = (_text(params.get("action")) or "update").lower()
    if action == "publish":
        raise NodeError("action `publish` reservee au Publisher (le calendrier la lit)", code=ERROR_INVALID)
    if action not in LOG_ACTIONS:
        raise NodeError(f"Action inconnue '{action}' ({', '.join(LOG_ACTIONS)})", code=ERROR_INVALID)

    project = _run_project(ctx, "le fil Activite est celui d'un projet")
    folder = as_path(ctx, inputs.get("folder"), "dossier") if _text(inputs.get("folder")) else None
    return text, action, folder, project


def _simulate_log_activity(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    text, action, folder, _project = _log_args(ctx, inputs, params)
    return {"lines": [_line("activity", f"ecrirait dans le fil Activite ({action}) : {text}", folder)], "outputs": {}}


@flow_node(
    "flux.log_activity",
    "LogActivity",
    icon="ScrollText",
    inputs=[
        _EXEC,
        port(
            "text",
            "str",
            "Texte (nom de fichier ou message)",
            "Text (file name or message)",
            "Daily copie",
            required=True,
        ),
        port("folder", "dir", "Dossier lie (optionnel)", "Related folder (optional)"),
    ],
    outputs=list(_EXITS),
    params=[
        port(
            "action",
            "str",
            "update, import ou error",
            "update, import or error",
            "update",
            default="update",
            choices=LOG_ACTIONS,
        ),
    ],
    effect=True,
    simulate=_simulate_log_activity,
    shelf=80,
    aliases=["activite", "journal", "log"],
    doc_fr="Poste un evenement dans le fil Activite du projet (vu par l'equipe).",
    doc_en="Posts an event in the project Activity feed (seen by the team).",
)
def log_activity(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """One event in the project feed."""
    text, action, folder, project = _log_args(ctx, inputs, params)
    if not _plugged_host().log_event(_run_user(ctx), action, project, filename=text, dest_folder=folder):
        raise NodeError("Le fil Activite n'a pas pu etre ecrit")
    return {}


# -- TeamReply (ADR 0081) ---------------------------------------------------------------------------


def _reply_args(ctx: NodeContext, inputs: Values) -> tuple[str, Values]:
    """(answer, the Team command that started the run, {} when the run did not come from the chat)."""
    text = _required_text(inputs.get("text"), "text")
    command = ctx.payload if ctx.payload.get("message_id") else {}
    return text, command


def _simulate_team_reply(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    text, command = _reply_args(ctx, inputs)
    where = f"#{command.get('channel') or 'general'}" if command else "nulle part (run hors d'une commande)"
    return {"lines": [_line("chat", f"repondrait dans {where} : {text}")], "outputs": {}}


@flow_node(
    "flux.team_reply",
    "TeamReply",
    icon="MessageSquareReply",
    inputs=[_EXEC, port("text", "str", "Reponse", "Answer", "Zip pret : //server/proj/SEQ010.zip", required=True)],
    outputs=list(_EXITS),
    effect=True,
    simulate=_simulate_team_reply,
    shelf=50,
    aliases=["repondre", "reponse", "chat", "team", "commande", "reply"],
    doc_fr="Repond a la commande du chat Team (TeamCommand) : message signe FLUX dans le fil du message, meme "
    "canal. Lance autrement (Run de l'editeur), il ne poste rien et le note dans le journal.",
    doc_en="Answers the Team chat command (TeamCommand): a message signed FLUX in the thread of the message, "
    "same channel. Started another way (editor Run), it posts nothing and says so in the log.",
)
def team_reply(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """A FLUX answer in the thread of the Team command that started the run."""
    text, command = _reply_args(ctx, inputs)
    if not command:
        ctx.log(f"Pas de commande Team a qui repondre (run hors du chat) : {text}", "warn")
        return {}

    project = _run_project(ctx, "le chat est celui d'un projet")
    host = _plugged_host()
    channel = str(command.get("channel") or "general")
    message_id = host.post_message(
        REPLY_NAME,
        text,
        project,
        channel=channel,
        reply_to=command.get("thread") or command.get("message_id"),
        via=command.get("user"),
        audience=host.channel_audience(project, channel),
    )
    if message_id is None:
        raise NodeError("La reponse n'a pas pu etre ecrite dans le chat")
    return {}


# -- shared reading of the run ----------------------------------------------------------------------


def _plugged_host() -> ActivityHost:
    if _host is None:
        raise NodeError("Aucun fil Activite branche : l'hote de Flows n'a pas appele use_activity")
    return _host


def _run_project(ctx: NodeContext, why: str) -> str:
    project = _text(ctx.context.get("project"))
    if not project:
        raise NodeError(f"Pas de projet : {why}")
    return project


def _run_user(ctx: NodeContext) -> str:
    return _text(ctx.context.get("user")) or "unknown"


def _line(kind: str, text: str, path: object = None) -> Values:
    return {"kind": kind, "text_fr": text, "path": str(path) if path is not None else None}


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _required_text(value: object, what: str) -> str:
    text = _text(value)
    if not text:
        raise NodeError(f"{what} manquant", code=ERROR_INVALID)
    return text

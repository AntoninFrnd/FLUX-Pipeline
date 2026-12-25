"""The Discord bot's slash commands and the texts it answers with (ADR 0073). Pure, no I/O.

/link, /mentions and /calendar are answered ephemerally (only the caller sees); all but /link need an account linked
by /link. Discord keeps a message under MAX_CHARS: lists are cut between whole lines and the rest is announced.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence

from flux_runtime.json_files import JsonEntry

MAX_CHARS = 2000
LIST_MAX = 10
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I
NOT_LINKED = "Ce compte Discord n'est pas lie a FLUX : tape /link."
UNKNOWN_COMMAND = "Commande inconnue."
CODE_NOT_SAVED = "FLUX n'a pas pu enregistrer le code, reessaie."

COMMANDS: list[JsonEntry] = [
    {
        "name": "link",
        "type": 1,
        "description": "Lier ton compte Discord a ton compte FLUX (code a coller dans FLUX)",
        "contexts": [0, 1],
    },
    {"name": "mentions", "type": 1, "description": "Tes mentions FLUX non lues dans ce projet", "contexts": [0, 1]},
    {
        "name": "calendar",
        "type": 1,
        "description": "Tes elements du calendrier et les propositions a valider",
        "contexts": [0, 1],
    },
]


def invite_url(app_id: str) -> str:
    """The invite link of the bot.

    DMs, slash commands and buttons need no channel permission: the bot only has to share a server with
    the artists it writes to.
    """
    return f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot%20applications.commands&permissions=0"


def new_code() -> str:
    """A fresh 8-character /link code."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))


def link_reply(code: str) -> str:
    """The /link answer that shows *code*."""
    return (
        f"Ton code : **{code}** (valable 10 minutes, une seule fois).\n"
        f"Colle-le dans FLUX : Parametres > Utilisateur > Notifications Discord > Lier."
    )


def mentions_reply(project: str, mentions: Sequence[JsonEntry], limit: int = LIST_MAX) -> str:
    """The /mentions answer: the unread mentions of *project* (or without a project)."""
    mine: list[JsonEntry] = []
    for mention in mentions:
        mention_project = mention.get("project") or ""
        if mention_project in ("", project):
            mine.append(mention)

    if not mine:
        return f"Aucune mention non lue dans {project}."
    lines = [f"{len(mine)} mention(s) non lue(s) dans {project} :"]
    for mention in mine[:limit]:
        when = f"{mention.get('date', '')} {mention.get('time', '')}"
        lines.append(f"- {when} **{mention.get('from_user', '?')}** : {one_line(mention.get('text'))}")
    if len(mine) > limit:
        lines.append(f"- et {len(mine) - limit} autres dans FLUX")
    return fit(lines)


def calendar_reply(project: str, items: Sequence[JsonEntry], today: str, limit: int = LIST_MAX) -> str:
    """The /calendar answer: proposals waiting for my answer, then my open items (not done, not declined)."""
    proposed = sorted((item for item in items if item.get("status") == "proposed"), key=_by_start)
    mine = sorted((item for item in items if item.get("status") in ("accepted", "in_progress")), key=_by_start)
    if not proposed and not mine:
        return f"Rien pour toi dans le calendrier de {project}."

    lines: list[str] = []
    if proposed:
        lines.append(f"{len(proposed)} proposition(s) a valider dans {project} :")
        for item in proposed[:limit]:
            title = one_line(item.get("title"), 200)
            lines.append(f"- {_span(item)} **{title}** (de {item.get('created_by') or '?'})")
        if len(proposed) > limit:
            lines.append(f"- et {len(proposed) - limit} autres dans FLUX")
        lines.append("Pour repondre : Calendrier dans FLUX.")
    if mine:
        lines.append(f"Tes elements en cours dans {project} :")
        for item in mine[:limit]:
            state = "en cours" if item.get("status") == "in_progress" else "pas commence"
            if str(item.get("end") or "") < today:
                state += ", en retard"
            lines.append(f"- {_span(item)} **{one_line(item.get('title'), 200)}** ({state})")
        if len(mine) > limit:
            lines.append(f"- et {len(mine) - limit} autres dans FLUX")
    return fit(lines)


def with_result(original: str, result: str) -> str:
    """The DM text followed by what the click did, within Discord's MAX_CHARS."""
    line = "\n> " + result
    room = MAX_CHARS - len(line)
    head = original if len(original) <= room else original[: max(0, room - 3)] + "..."
    return (head + line)[:MAX_CHARS]


def clip_message(text: str) -> str:
    """*text* cut to Discord's MAX_CHARS."""
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 3] + "..."


def one_line(text: object, size: int = 300) -> str:
    """*text* on one line, at most *size* characters."""
    return " ".join(str(text or "").split())[:size]


def fit(lines: Sequence[str]) -> str:
    """Join whole lines up to MAX_CHARS; the rest is announced, never cut mid-line."""
    tail = "- (suite dans FLUX)"
    kept: list[str] = []
    size = 0
    for line in lines:
        if size + len(line) + 1 > MAX_CHARS - len(tail) - 1:
            kept.append(tail)
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(kept)


def _span(item: JsonEntry) -> str:
    start, end = str(item.get("start") or ""), str(item.get("end") or "")
    return start if start == end or not end else f"{start} > {end}"


def _by_start(item: JsonEntry) -> tuple[str, str]:
    return str(item.get("start") or ""), str(item.get("end") or "")

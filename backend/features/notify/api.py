"""Public door of notify: the only module other code imports from features.notify.

Notify sends phone messages (Discord DM, ADR 0062) when someone is mentioned, a task changes or
a file is published, through an outbox that retries. The app starts and stops the Discord bots
and drains the outbox at launch; the bot can also run as its own process.
"""

from __future__ import annotations

from features.notify.bot_host import run_cli as run_discord_bot_cli
from features.notify.discord_bot import start_all as start_discord_bots
from features.notify.discord_bot import stop_all as stop_discord_bots
from features.notify.dispatch import kick as kick_dispatch
from features.notify.hooks import on_mentions, on_production, on_publish
from features.notify.outbox import load as load_outbox

__all__ = [
    "kick_dispatch",
    "load_outbox",
    "on_mentions",
    "on_production",
    "on_publish",
    "run_discord_bot_cli",
    "start_discord_bots",
    "stop_discord_bots",
]

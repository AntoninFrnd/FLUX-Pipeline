"""flux_notify: FLUX phone notifications, a Discord DM from the project's bot or the webhook (ADR 0062, 0073, 0091).

Public names are re-exported here; the layers below are the brick's own business.
"""

from flux_runtime.json_files import JsonEntry

from flux_notify.core.events import EVENT_TYPES, format_digest, format_text, make_event, production_changes
from flux_notify.core.ports import (
    Accounts,
    Calendar,
    CurrentUser,
    HeadlessCommand,
    Mentions,
    People,
    ProductionChanged,
    PublishFeed,
    SetupFiles,
    TaskBoard,
)
from flux_notify.core.settings import PROJECT_DEFAULTS, USER_DEFAULTS, public_project
from flux_notify.infrastructure.bot_process import FLAG as HEADLESS_FLAG
from flux_notify.infrastructure.machine_files import MachineFiles, machine_folder
from flux_notify.infrastructure.relay_http import SendResult
from flux_notify.infrastructure.token_vault import SecretError
from flux_notify.services.discord_bot import bot_enabled, check_token, host_name, notify_enabled
from flux_notify.services.kit import PROCESS, HostPorts, NotifyKit, assemble

__all__ = [
    "EVENT_TYPES",
    "HEADLESS_FLAG",
    "PROCESS",
    "PROJECT_DEFAULTS",
    "USER_DEFAULTS",
    "Accounts",
    "Calendar",
    "CurrentUser",
    "HeadlessCommand",
    "HostPorts",
    "JsonEntry",
    "MachineFiles",
    "Mentions",
    "NotifyKit",
    "People",
    "ProductionChanged",
    "PublishFeed",
    "SecretError",
    "SendResult",
    "SetupFiles",
    "TaskBoard",
    "assemble",
    "bot_enabled",
    "check_token",
    "format_digest",
    "format_text",
    "host_name",
    "machine_folder",
    "make_event",
    "notify_enabled",
    "production_changes",
    "public_project",
]

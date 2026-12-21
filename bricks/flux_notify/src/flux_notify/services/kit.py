"""Every notify service wired on one set of ports, and the state one process keeps (its bots, its run mode).

The host builds a kit at each call (its ports read their values at call time); the bots and the queue worker are
process-wide, so they outlive the kit that started them.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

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
from flux_notify.infrastructure.bot_process import ProcessLock, StartupShortcut, startup_folder
from flux_notify.infrastructure.machine_files import MachineFiles, OutboxFile, SentIds
from flux_notify.infrastructure.token_vault import TokenVault
from flux_notify.services.bot_desk import BotDesk
from flux_notify.services.bot_host import BotHost
from flux_notify.services.discord_bot import SENT_KEEP_S, BotContext, BotRegistry
from flux_notify.services.dispatcher import Dispatcher
from flux_notify.services.settings_store import NotifyStore


@dataclass
class ProcessState:
    """What this process keeps between kits: its bots and whether it is the headless bot process."""

    bots: BotRegistry = field(default_factory=BotRegistry)
    mode: str = "app"


PROCESS = ProcessState()


@dataclass(frozen=True)
class NotifyKit:
    """The notify services of one call."""

    store: NotifyStore
    dispatcher: Dispatcher
    desk: BotDesk
    host: BotHost
    vault: TokenVault
    process_lock: ProcessLock
    shortcut: StartupShortcut
    people: People
    publish_feed: PublishFeed


@dataclass(frozen=True)
class HostPorts:
    """Everything the host plugs in."""

    setup: SetupFiles
    people: People
    accounts: Accounts
    mentions: Mentions
    calendar: Calendar
    board: TaskBoard
    publish_feed: PublishFeed
    production_changed: ProductionChanged
    current_user: CurrentUser
    headless_command: HeadlessCommand


def assemble(ports: HostPorts, machine: MachineFiles, environment: Mapping[str, str]) -> NotifyKit:
    """The kit on *ports*, with this PC's files in *machine* and the Startup folder read from *environment*."""
    store = NotifyStore(ports.setup, ports.people)
    desk = BotDesk(
        store, ports.people, ports.accounts, ports.mentions, ports.calendar, ports.board, ports.production_changed
    )
    dispatcher = Dispatcher(
        store, OutboxFile(machine.queue), ports.accounts, PROCESS.bots, desk.components_for, ports.current_user
    )
    vault = TokenVault(machine.tokens)
    process_lock = ProcessLock(machine.bot_lock, PROCESS.mode)
    context = BotContext(store=store, desk=desk, sent_ids=lambda project: _sent_ids(machine, project))
    return NotifyKit(
        store=store,
        dispatcher=dispatcher,
        desk=desk,
        host=BotHost(PROCESS.bots, vault, context, process_lock),
        vault=vault,
        process_lock=process_lock,
        shortcut=StartupShortcut(startup_folder(environment), ports.headless_command),
        people=ports.people,
        publish_feed=ports.publish_feed,
    )


def _sent_ids(machine: MachineFiles, project: str) -> SentIds:
    path: Path = machine.sent_ids(project)
    return SentIds(path, SENT_KEEP_S)

"""Command line of notify, without the FLUX backend.

`flux-notify queue` prints the local send queue of this PC; `flux-notify flush` sends what is ready (recipients
need the backend: alone an item without a known channel is dropped as no_channel);
`flux-notify --setup DIR settings` prints the project settings of a setup folder (webhook masked);
`flux-notify tokens` lists the projects whose bot token is on this PC (never the token).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from flux_notify.core import settings
from flux_notify.infrastructure.machine_files import MachineFiles, OutboxFile, machine_folder
from flux_notify.infrastructure.standalone import FolderSetup, Nobody, no_headless, no_production_hook, no_user
from flux_notify.services.kit import HostPorts, NotifyKit, assemble


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    arguments = _parser().parse_args(argv)
    machine = MachineFiles(arguments.machine or machine_folder(os.environ))
    kit = _kit(arguments.setup, machine)

    if arguments.command == "queue":
        result: object = OutboxFile(machine.queue).load()
    elif arguments.command == "flush":
        result = kit.dispatcher.flush()
    elif arguments.command == "settings":
        result = settings.public_project(kit.store.read_project(""))
    else:
        result = kit.vault.projects()

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0


def _kit(setup: Path, machine: MachineFiles) -> NotifyKit:
    nobody = Nobody()
    ports = HostPorts(
        setup=FolderSetup(setup),
        people=nobody,
        accounts=nobody,
        mentions=nobody,
        calendar=nobody,
        board=nobody,
        publish_feed=nobody,
        production_changed=no_production_hook,
        current_user=no_user,
        headless_command=no_headless,
    )
    return assemble(ports, machine, os.environ)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-notify", description="FLUX phone notifications of this PC.")
    parser.add_argument("--setup", type=Path, default=Path(), help="a project's setup folder (_flux_setup)")
    parser.add_argument("--machine", type=Path, default=None, help="this PC's notify folder (default %%APPDATA%%)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("queue", help="the local send queue")
    commands.add_parser("flush", help="send what is ready")
    commands.add_parser("settings", help="the project settings of the setup folder")
    commands.add_parser("tokens", help="projects whose bot token is on this PC")
    return parser

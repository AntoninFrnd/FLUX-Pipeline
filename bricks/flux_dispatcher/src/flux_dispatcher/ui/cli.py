"""Command line of the dispatcher, without the FLUX backend: the local backend only.

`flux-dispatcher settings [--pipe FILE] [--project FILE]` prints the effective settings;
`flux-dispatcher run PROGRAM [ARGS...]` runs one task on this workstation, waits for it and prints its
report (exit code 0 when it ended without error). A farm backend needs the FLUX backend, which plugs it in.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from flux_dispatcher.core.jobs import FINAL_STATES, DispatchError, DispatchJob, make_task
from flux_dispatcher.infrastructure.local_backend import NAME as LOCAL
from flux_dispatcher.infrastructure.local_backend import LocalBackend
from flux_dispatcher.infrastructure.settings_files import SettingsFiles
from flux_dispatcher.services.dispatching import Dispatcher

POLL_EVERY_S = 0.5


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    parser = argparse.ArgumentParser(prog="flux-dispatcher", description="FLUX dispatcher (local backend).")
    parser.add_argument("--pipe", type=Path, help="pipe settings file (CONFIG/dispatcher.json)")
    parser.add_argument("--project", type=Path, help="project settings file, read over the pipe file")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("settings", help="print the effective settings")
    run = commands.add_parser("run", help="run one declared program here and wait for it")
    run.add_argument("program", help="a program declared in the settings (husk, hython, mayapy...)")
    run.add_argument("args", nargs=argparse.REMAINDER, help="its arguments")
    arguments = parser.parse_args(argv)

    files = SettingsFiles(pipe=arguments.pipe, project=arguments.project)
    dispatcher = Dispatcher({LOCAL: LocalBackend()}, lambda _project_path: files)

    try:
        if arguments.command == "settings":
            _print(dispatcher.settings(None))
            return 0
        return _run(dispatcher, arguments.program, arguments.args)
    except DispatchError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2


def _run(dispatcher: Dispatcher, program: str, args: list[str]) -> int:
    job = DispatchJob(title=program, user="", project="", tasks=[make_task(program, program, list(args))])
    job_id = str(dispatcher.submit(job, None)["job_id"])

    report = dispatcher.status(job_id)
    while report["state"] not in FINAL_STATES:
        time.sleep(POLL_EVERY_S)
        report = dispatcher.status(job_id)

    _print(report)
    return 0 if report["state"] == "done" else 1


def _print(document: object) -> None:
    sys.stdout.write(json.dumps(document, indent=2) + "\n")

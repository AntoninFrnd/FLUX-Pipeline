"""Command line of FLUX Work, without the FLUX backend.

`flux-houdini-work status FOLDER [--based-on wNNN] [--author A --host H]` prints what the HDA shows for a task folder;
`flux-houdini-work identify SCENE` prints the task of an opened scene (null for a free scene);
`flux-houdini-work autosave` prints this machine's autosave interval and folder;
`flux-houdini-work backups PROJECT_DIR PROJECT_NAME [--days N]` lists the Houdini backups the cleaner would delete
(it walks the project: no pipeline index here). Deleting stays in FLUX, where a user validates the list.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_houdini_work.infrastructure import autosave, work_store
from flux_houdini_work.services import backup_cleaner


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 on a refused request or an unreadable folder)."""
    arguments = _parser().parse_args(argv)

    try:
        result = _apply(arguments)
    except (OSError, work_store.WorkError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0


def _apply(arguments: argparse.Namespace) -> object:
    if arguments.command == "status":
        return work_store.task_status(
            arguments.folder, based_on=arguments.based_on, author=arguments.author, host=arguments.host
        )

    if arguments.command == "identify":
        return work_store.identify(arguments.scene)

    if arguments.command == "autosave":
        return {"minutes": autosave.interval_minutes(), "dir": autosave.autosave_root().as_posix()}

    return backup_cleaner.scan(arguments.project_dir, arguments.project_name, days=arguments.days)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-houdini-work", description="FLUX Work: Houdini work scene versions.")
    commands = parser.add_subparsers(dest="command", required=True)

    status = commands.add_parser("status", help="versions, lock and divergence of a task folder")
    status.add_argument("folder", type=Path, help="the task folder (.../work/houdini/<step>)")
    status.add_argument("--based-on", default="", help="the version this session loaded")
    status.add_argument("--author", default="", help="who asks (read-only flag)")
    status.add_argument("--host", default="", help="the machine that asks (read-only flag)")

    identify = commands.add_parser("identify", help="the task of an opened scene")
    identify.add_argument("scene", type=Path, help="a wNNN.hip / .hiplc / .hipnc scene")

    commands.add_parser("autosave", help="this machine's autosave interval and folder")

    backups = commands.add_parser("backups", help="the Houdini backups the cleaner would delete")
    backups.add_argument("project_dir", type=Path, help="the project folder")
    backups.add_argument("project_name", help="the project name (its autosave copies)")
    backups.add_argument("--days", type=int, default=None, help="age in days past which a backup goes")

    return parser

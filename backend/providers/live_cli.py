"""`flux live show|lock|unlock`: the live version of a task from the command line, by the same functions as the routes.

flux live show PROJECT asset hero --step geo
flux live lock PROJECT shot 0010 --parent 010 --step anm --task polish --version v005 --reason "v006 is broken"
flux live unlock PROJECT asset hero --step geo

The answer is the JSON of the routes; the exit code is 1 when it is refused, with the reason on stderr.
"""

from __future__ import annotations

import argparse
import json
import sys

from features.roles.api import RoleError
from flux_contracts import Traits

from providers import live_versions, wire


def main(argv: list[str] | None = None) -> int:
    """Run `flux live`; returns the process exit code."""
    arguments = _parser().parse_args(argv)
    try:
        state = _run(arguments)
    except (live_versions.NotPublishedError, RoleError, ValueError, OSError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(json.dumps(live_versions.to_json(state), ensure_ascii=False, indent=2) + "\n")
    return 0


def _run(arguments: argparse.Namespace) -> live_versions.LiveVersion:
    ref = wire.ref_of(arguments.project, arguments.kind, arguments.name, arguments.parent)
    traits = Traits(_given(arguments))
    if arguments.command == "lock":
        return live_versions.lock(
            ref, traits, arguments.version, arguments.reason, accept_missing=arguments.accept_missing
        )
    if arguments.command == "unlock":
        return live_versions.unlock(ref, traits)
    return live_versions.show(ref, traits)


def _given(arguments: argparse.Namespace) -> dict[str, str]:
    values = {"step": arguments.step, "task": arguments.task, "variant": arguments.variant}
    return {name: value for name, value in values.items() if value}


def _parser() -> argparse.ArgumentParser:
    address = argparse.ArgumentParser(add_help=False)
    address.add_argument("project")
    address.add_argument("kind", choices=("asset", "shot"))
    address.add_argument("name")
    address.add_argument("--parent", help="the sequence of a shot")
    address.add_argument("--step", required=True)
    address.add_argument("--task", help="default: the usual task of the step")
    address.add_argument("--variant", help="default: main")

    parser = argparse.ArgumentParser(prog="flux live", description="The live version of a task, automatic or locked.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show", parents=[address], help="which version is live, and who locked it")
    commands.add_parser("unlock", parents=[address], help="follow the newest version again")
    lock = commands.add_parser("lock", parents=[address], help="keep live on a version, for every format")
    lock.add_argument("--version", required=True, help="vNNN")
    lock.add_argument("--reason", required=True)
    lock.add_argument("--accept-missing", action="store_true", help="lock even if the version lacks a format")
    return parser

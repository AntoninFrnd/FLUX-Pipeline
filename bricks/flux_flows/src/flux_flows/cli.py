"""Command line of Flows: `flux flows run` (ADR 0101).

`flux flows run NAME [--project P] [--dry] [--version N] [--set KEY=VALUE ...]` runs a flow like
the app's Run button (direct_run.py) and prints its run record as JSON. Exit code: 0 when the run
ended ok, 1 when it ran and did not end ok, 2 when it could not start. The host (flux_cli.py)
plugs the node packs before calling main.
"""

from __future__ import annotations

import argparse
import json
import sys

from flux_flows.direct_run import FlowRunError, run_flow

EXIT_OK = 0
EXIT_RUN_FAILED = 1
EXIT_NOT_STARTED = 2


def main(argv: list[str] | None = None) -> int:
    """Run the Flows CLI; returns the process exit code."""
    parser = argparse.ArgumentParser(prog="flux flows", description="FLUX Flows: run a flow without the editor.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a flow (its active version) and wait for its end")
    run.add_argument("name", help="flow name, resolved perso > project > team > shipped")
    run.add_argument("--project", help="project name (project flows, project context)")
    run.add_argument("--dry", action="store_true", help="dry run of the saved file (TD box)")
    run.add_argument("--version", type=int, help="run this frozen version (TD box)")
    run.add_argument(
        "--set",
        dest="values",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="an interface input, repeatable; a list is comma separated",
    )
    arguments = parser.parse_args(argv)

    try:
        record = run_flow(
            arguments.name,
            project=arguments.project,
            values=_parse_values(arguments.values),
            dry=arguments.dry,
            version=arguments.version,
        )
    except FlowRunError as exc:
        sys.stderr.write(f"{exc}\n")
        return EXIT_NOT_STARTED

    sys.stdout.write(json.dumps(record, indent=2, default=str) + "\n")
    if record.get("status") in ("refused", "skipped"):
        return EXIT_NOT_STARTED
    return EXIT_OK if record.get("status") == "ok" else EXIT_RUN_FAILED


def _parse_values(pairs: list[str]) -> dict[str, str]:
    """KEY=VALUE texts to a dict; a pair without `=` is refused before anything runs."""
    values: dict[str, str] = {}
    for pair in pairs:
        key, separator, text = pair.partition("=")
        if not separator or not key.strip():
            raise SystemExit(f"--set attend KEY=VALUE, recu `{pair}`")
        values[key.strip()] = text
    return values


if __name__ == "__main__":
    raise SystemExit(main())

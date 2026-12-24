"""Command line of Flows: `flux flows run` and `flux flows serve` (ADR 0101).

`flux flows run NAME [--project P] [--dry] [--version N] [--set KEY=VALUE ...]` runs a flow like
the app's Run button (direct_run.py) and prints its run record as JSON. Exit code: 0 when the run
ended ok, 1 when it ran and did not end ok, 2 when it could not start.

`flux flows serve [--port N] [--scheduler]` serves the Flows routes on this machine until Ctrl+C (serve.py). Exit
code: 2 when it could not start. The host (flux_cli.py) plugs the ports and node packs before calling main.
"""

from __future__ import annotations

import argparse
import json
import sys

from flux_flows.services.direct_run import FlowRunError, run_flow

EXIT_OK = 0
EXIT_RUN_FAILED = 1
EXIT_NOT_STARTED = 2


def main(argv: list[str] | None = None) -> int:
    """Run the Flows CLI; returns the process exit code."""
    parser = argparse.ArgumentParser(
        prog="flux flows", description="FLUX Flows: run a flow without the editor, or serve its routes."
    )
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

    server = commands.add_parser("serve", help="serve the Flows routes on this machine only, behind the API token")
    server.add_argument(
        "--port", type=int, help="port to take (default: 8765 when free, else a free one; 0: a free one)"
    )
    server.add_argument("--scheduler", action="store_true", help="also run the active flows of the team here")
    arguments = parser.parse_args(argv)

    if arguments.command == "serve":
        return _serve(arguments.port, with_scheduler=arguments.scheduler)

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


def _serve(port: int | None, *, with_scheduler: bool) -> int:
    """Serve until Ctrl+C; the web server is imported here so that `run` works without it."""
    try:
        from flux_flows.ui.serve import ServeError, serve  # noqa: PLC0415 - optional dependency (the `serve` extra)
    except ModuleNotFoundError as exc:
        sys.stderr.write(f"`serve` needs {exc.name}: pip install flux-flows[serve]\n")
        return EXIT_NOT_STARTED

    try:
        serve(port, with_scheduler=with_scheduler)
    except ServeError as exc:
        sys.stderr.write(f"{exc}\n")
        return EXIT_NOT_STARTED
    return EXIT_OK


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

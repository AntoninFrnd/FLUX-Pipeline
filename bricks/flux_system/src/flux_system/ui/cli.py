"""Command line of the system housekeeping, without the FLUX backend.

`flux-system flows-manual [--docs D] [--manual-dir M]` rebuilds the Flows manual (defaults: docs/user/flows and
backend/resources/manual, read from the repo root);
`flux-system disk-usage --projects P [--project X] [--limit N]` prints the disk page from the pipeline indexes;
`flux-system disk-refresh --projects P --author A [--project X]` walks the projects and rewrites their indexes.
The uninstall cleanup needs the DCC drivers of FLUX: it only runs inside the backend (`--uninstall-cleanup`).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from flux_system.infrastructure.index_files import PipelineIndexes
from flux_system.services.disk_usage import DiskUsage
from flux_system.services.flows_manual import FlowsManual

DEFAULT_DOCS_DIR = Path("docs") / "user" / "flows"
DEFAULT_MANUAL_DIR = Path("backend") / "resources" / "manual"
# The per-project setup folder of FLUX, where the pipeline index lives.
DEFAULT_SETUP_DIR = "_flux_setup"
DEFAULT_LIMIT = 200


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when a folder or file could not be read or written)."""
    arguments = _parser().parse_args(argv)

    try:
        result = _apply(arguments)
    except OSError as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0


def _apply(arguments: argparse.Namespace) -> object:
    if arguments.command == "flows-manual":
        return str(FlowsManual(arguments.docs, arguments.manual_dir).write())

    projects_dir: Path = arguments.projects
    disk = DiskUsage(projects_dir=lambda: projects_dir, indexes=PipelineIndexes(arguments.setup_dir))
    project: str | None = arguments.project or None

    if arguments.command == "disk-refresh":
        return disk.refresh(project, arguments.limit, author=arguments.author)

    return disk.scan(project, arguments.limit)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-system", description="FLUX system housekeeping.")
    commands = parser.add_subparsers(dest="command", required=True)

    flows = commands.add_parser("flows-manual", help="rebuild the Flows manual from its Markdown")
    flows.add_argument("--docs", type=Path, default=DEFAULT_DOCS_DIR, help="the docs/user/flows folder")
    flows.add_argument("--manual-dir", type=Path, default=DEFAULT_MANUAL_DIR, help="the folder of FLUX_Manuel.html")

    disk_commands = (("disk-usage", "the heaviest files, from the indexes"), ("disk-refresh", "rewrite the indexes"))
    for name, help_text in disk_commands:
        disk = commands.add_parser(name, help=help_text)
        disk.add_argument("--projects", type=Path, required=True, help="the folder holding one folder per project")
        disk.add_argument("--project", default="", help="one project only")
        disk.add_argument("--limit", type=int, default=DEFAULT_LIMIT, help="how many files to list")
        disk.add_argument("--setup-dir", default=DEFAULT_SETUP_DIR, help="the setup folder name inside a project")
        if name == "disk-refresh":
            disk.add_argument("--author", required=True, help="who asked for the refresh")

    return parser

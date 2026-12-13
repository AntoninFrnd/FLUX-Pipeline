"""Command line: `flux-example <publish dir>` writes the next version folder name."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from flux_example.infrastructure.disk_store import DiskVersionStore
from flux_example.services.publishing import next_version_folder


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code."""
    parser = argparse.ArgumentParser(description="Next version folder of a publish directory.")
    parser.add_argument("directory", type=Path, help="the publish directory holding v001, v002...")
    arguments = parser.parse_args(argv)

    store = DiskVersionStore(arguments.directory)
    sys.stdout.write(next_version_folder(store) + "\n")
    return 0

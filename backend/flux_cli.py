"""The `flux` command: one entry, one subcommand per brick (ADR 0101 point 1).

`flux <brick> <command> ...` hands the rest of the line to the brick's own CLI, e.g.
`flux flows run publish_maya --dry` or `flux dispatcher settings`. Built as flux.exe (console) next to
flux_backend.exe on the same _internal (packaging/backend.spec). A brick's CLI is imported only when
asked, so a broken brick never breaks the others. Flows runs nodes of other bricks: the FLUX wiring of
those packs is plugged first, and the artist of this workstation is set, as the backend does at startup.
`flux live` is the one command of FLUX itself, not of a brick: the live version of a publish, for the same artist.
"""

from __future__ import annotations

import argparse
import importlib
import logging
import sys
from collections.abc import Callable

# Imported for its effect: it puts the src folder of each brick on sys.path in dev (core/__init__.py).
import core  # noqa: F401  # pyright: ignore[reportUnusedImport]
from brick_table import CLI_MODULES


def main(argv: list[str] | None = None) -> int:
    """Run `flux`; returns the process exit code of the brick's CLI."""
    parser = argparse.ArgumentParser(prog="flux", description="FLUX command line, one subcommand per brick.")
    parser.add_argument("brick", choices=sorted(CLI_MODULES), help="the brick to talk to")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="the brick's command and its arguments")
    arguments = parser.parse_args(argv)

    # Node logs and run warnings go to the console, the JSON answers to stdout.
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)

    if arguments.brick == "flows":
        from node_packs import plug_node_packs  # noqa: PLC0415 - FLUX wiring only for the brick that runs nodes

        plug_node_packs()
    if arguments.brick in ("flows", "live"):
        use_saved_artist()

    brick_main: Callable[[list[str]], int] = importlib.import_module(CLI_MODULES[arguments.brick]).main
    return brick_main(arguments.args)


def use_saved_artist() -> None:
    """The artist saved on this workstation becomes the current one; without it every right is refused."""
    from core import config  # noqa: PLC0415 - only for the brick that needs it
    from features.accounts import api as accounts_door  # noqa: PLC0415

    artist = accounts_door.follow_rename(config.get("username"))
    if artist:
        config.set_current_user(artist)


if __name__ == "__main__":
    raise SystemExit(main())

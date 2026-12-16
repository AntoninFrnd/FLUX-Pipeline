"""Command line of the publisher, without the FLUX backend: the texture conform, which needs no publish store.

`flux-publisher conform INPUT... [-o OUT] [-j N] [--force] [--no-colorconvert]` writes mipped .tx files beside
the sources (files, folders or `<UDIM>` patterns) and prints one line per file. Publishing needs the pipe's
layout store, so it runs through the FLUX backend only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from flux_publisher.core.textures import DEFAULT_COLOR_IN, DEFAULT_COLOR_OUT, ConformSummary
from flux_publisher.infrastructure.texture_tx import conform_set

BYTES_PER_MB = 1024 * 1024


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when a texture failed to conform)."""
    arguments = _parser().parse_args(argv)
    summary = conform_set(
        arguments.inputs,
        out_dir=Path(arguments.out_dir) if arguments.out_dir else None,
        color_in=arguments.color_in,
        color_out=arguments.color_out,
        force=arguments.force,
        workers=arguments.workers,
        colorconvert=not arguments.no_colorconvert,
    )
    sys.stdout.write(_report(summary))
    return 0 if summary.failed == 0 else 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-publisher", description="Publisher tools that run without FLUX.")
    commands = parser.add_subparsers(dest="command", required=True)

    conform = commands.add_parser("conform", help="conform textures to mipped, tiled .tx (OpenImageIO)")
    conform.add_argument("inputs", nargs="+", help="files, folders or UDIM patterns (<UDIM> for the tile)")
    conform.add_argument("-o", "--out-dir", default=None, help="output folder (default: beside each source)")
    conform.add_argument("--color-in", default=DEFAULT_COLOR_IN)
    conform.add_argument("--color-out", default=DEFAULT_COLOR_OUT)
    conform.add_argument("-j", "--workers", type=int, default=None, help="parallel workers (default: CPU count)")
    conform.add_argument("--force", action="store_true", help="convert again even when the .tx is up to date")
    conform.add_argument("--no-colorconvert", action="store_true", help="keep the source pixels (no sRGB->linear)")

    return parser


def _report(summary: ConformSummary) -> str:
    """One line per source and per file left aside, then the totals."""
    lines: list[str] = []
    for result in summary.results:
        if result.status == "converted":
            sizes = f"{_megabytes(result.bytes_in)} -> {_megabytes(result.bytes_out)}"
            lines.append(
                f"  [ok]   {result.src.name:<48} -> {result.dst.name}  ({result.role}/{result.colorspace}, {sizes})"
            )
        elif result.status == "skipped":
            lines.append(f"  [skip] {result.src.name:<32} (unchanged)")
        else:
            lines.append(f"  [FAIL] {result.src.name:<32} {result.error}")
    lines += [f"  [ign]  {file.name:<48} (not a conformable texture, left as-is)" for file in summary.ignored]

    lines.append(
        f"\n{summary.converted} converted, {summary.skipped} skipped, {summary.failed} failed, "
        f"{len(summary.ignored)} ignored in {summary.seconds:.2f}s"
    )
    if summary.converted:
        lines.append(f"input {_megabytes(summary.bytes_in)} -> output {_megabytes(summary.bytes_out)}")
    return "\n".join(lines) + "\n"


def _megabytes(size: int) -> str:
    return f"{size / BYTES_PER_MB:.1f} MB"

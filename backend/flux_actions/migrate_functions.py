"""Rewrite the saved flows, pages and v1 actions of a pipe that name a FLUX function by its old module.

When a feature left for a brick, its modules went away and its functions stayed on its door
(features.<feature>.api). A file saved before still names "features.<feature>.<module>:<function>", which no
longer runs. From backend/:

    python -m flux_actions.migrate_functions <FLUX_ROOT>            lists the changes, writes nothing
    python -m flux_actions.migrate_functions <FLUX_ROOT> --write    writes them, FLUX closed on every workstation

Only the reference changes in a file: its comments and layout stay. Each changed file is first copied to
config/_backup_functions_<date>/. A reference found neither in its module nor on the door is left alone and listed.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import core  # noqa: F401  # pyright: ignore[reportUnusedImport] - puts the bricks on sys.path
import yaml
from flux_runtime.files import replace_text

from flux_actions.commands.call_function import ALLOWED_PACKAGES, resolve_function

# Everything a pipe saves as a flow, a page or a v1 action, frozen versions and trash included.
SAVED_FILES = (
    "config/actions/**/*.yml",
    "config/extensions/**/*.yml",
    "user_spec/*/flows/**/*.yml",
    "DOSSIER_PROJETS/*/_flux_setup/flows/**/*.yml",
    "DOSSIER_PROJETS/*/_flux_setup/pages/**/*.yml",
)
REFERENCE = re.compile(rf"(?:{'|'.join(ALLOWED_PACKAGES)})(?:\.\w+)+:\w+")


@dataclass
class FileReport:
    """What the command found in one file: old -> new references, those it leaves alone, or why it was skipped."""

    path: Path
    changes: dict[str, str] = field(default_factory=dict[str, str])
    unresolved: list[str] = field(default_factory=list[str])
    error: str = ""


def main(argv: list[str] | None = None) -> int:
    """Run the command; 0 = every reference resolves, 1 = something is left to fix by hand, 2 = not a pipe."""
    parser = argparse.ArgumentParser(prog="python -m flux_actions.migrate_functions", description=__doc__)
    parser.add_argument("root", type=Path, help="the FLUX_ROOT folder of the pipe")
    parser.add_argument("--write", action="store_true", help="write the changes (default: list them)")
    arguments = parser.parse_args(argv)

    root: Path = arguments.root
    if not (root / "config").is_dir():
        sys.stderr.write(f"{root} : pas un FLUX_ROOT (dossier config absent)\n")
        return 2

    reports = migrate_pipe(root, write=arguments.write)
    sys.stdout.write(_summary(root, reports, written=arguments.write))
    for report in reports:
        if report.unresolved or report.error:
            return 1
    return 0


def migrate_pipe(root: Path, *, write: bool) -> list[FileReport]:
    """A report for each file of the pipe at *root* that has something to say; the files change only with *write*."""
    backup = root / "config" / f"_backup_functions_{datetime.now():%Y%m%d_%H%M%S}"
    reports: list[FileReport] = []
    for path in _saved_files(root):
        report = FileReport(path)
        try:
            _migrate_file(report, backup / path.relative_to(root) if write else None)
        except (OSError, ValueError, yaml.YAMLError) as exc:  # one bad file never stops the others
            report.error = " ".join(str(exc).split())
        if report.changes or report.unresolved or report.error:
            reports.append(report)
    return reports


def current_reference(reference: str) -> str | None:
    """*reference* when it still runs, else the same function on the door of its feature, else None."""
    module_name, _, function_name = reference.partition(":")
    candidates = [reference]
    package, feature = module_name.split(".")[:2]
    if package == "features":
        candidates.append(f"features.{feature}.api:{function_name}")

    for candidate in candidates:
        try:
            resolve_function(candidate)
        except (ValueError, ImportError):
            continue
        return candidate
    return None


def _saved_files(root: Path) -> Iterator[Path]:
    for pattern in SAVED_FILES:
        yield from sorted(root.glob(pattern))


def _migrate_file(report: FileReport, backup: Path | None) -> None:
    # Bytes, not read_text: the line ends of the file are kept.
    text = report.path.read_bytes().decode("utf-8")
    for old in sorted(set(_references(yaml.safe_load(text)))):
        new = current_reference(old)
        if new is None:
            report.unresolved.append(old)
        elif new != old:
            report.changes[old] = new

    if backup is None or not report.changes:
        return
    for old, new in report.changes.items():
        text = re.sub(rf"(?<![\w.]){re.escape(old)}(?!\w)", new, text)
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(report.path, backup)
    # No newline translation: the line ends read above are written back as they were.
    replace_text(report.path, text, newline="\n")


def _references(value: object) -> Iterator[str]:
    """Every text of a YAML document that is a function reference, wherever it is."""
    if isinstance(value, str) and REFERENCE.fullmatch(value):
        yield value
    elif isinstance(value, dict):
        for item in value.values():  # pyright: ignore[reportUnknownVariableType]
            yield from _references(item)  # pyright: ignore[reportUnknownArgumentType]
    elif isinstance(value, list):
        for item in value:  # pyright: ignore[reportUnknownVariableType]
            yield from _references(item)  # pyright: ignore[reportUnknownArgumentType]


def _summary(root: Path, reports: list[FileReport], *, written: bool) -> str:
    lines: list[str] = []
    changed = 0
    for report in reports:
        lines.append(str(report.path.relative_to(root)))
        for old, new in report.changes.items():
            lines.append(f"  {old} -> {new}")
        for old in report.unresolved:
            lines.append(f"  A REPRENDRE A LA MAIN {old} : absente de son module et de la porte")
        if report.error:
            lines.append(f"  IGNORE : {report.error}")
        elif report.changes:
            changed += 1

    verb = "reecrit(s), copie(s) dans config/_backup_functions_*" if written else "a reecrire (rien ecrit : --write)"
    lines.append(f"{changed} fichier(s) {verb}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())

"""Command line of the settings, without the FLUX backend.

`flux-settings --prefs F switches` prints every switch of this machine (value = the env text);
`flux-settings --prefs F set NAME VALUE` saves a switch (VALUE in JSON: true, 4, 0.5, null for the default);
`flux-settings project P` prints the editable part of P/project.json;
`flux-settings project P --change JSON` merges a change into it after validation.
Without the backend there is no project.json schema and no healing of the file: only the brick's own rules apply.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import cast

from flux_runtime.json_files import FilePrefs

from flux_settings.core.errors import SettingError
from flux_settings.core.switches import SWITCHES
from flux_settings.infrastructure.settings_files import FolderProjectFiles
from flux_settings.services.machine_switches import MachineSwitches
from flux_settings.services.project_settings import ProjectSettings

# The LAST storage modes and link threshold FLUX publishes with.
STANDALONE_LAST_MODES = ("layer", "copy", "link")
STANDALONE_LINK_THRESHOLD_GB = 2.0


def main(argv: list[str] | None = None) -> int:
    """Run the CLI; returns the process exit code (1 when a value was refused)."""
    arguments = _parser().parse_args(argv)

    try:
        result = _apply(arguments)
    except (SettingError, ValueError, OSError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1

    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return 0


def _apply(arguments: argparse.Namespace) -> object:
    if arguments.command == "project":
        settings = ProjectSettings(
            files=FolderProjectFiles(),
            last_modes=STANDALONE_LAST_MODES,
            default_link_threshold_gb=STANDALONE_LINK_THRESHOLD_GB,
        )
        if arguments.change is None:
            return settings.read(arguments.project)
        return settings.write(arguments.project, _json_object(arguments.change))

    switches = MachineSwitches(
        prefs=FilePrefs(arguments.prefs),
        environment=os.environ,
        launch_environment={},
        effective_value=lambda name: os.environ.get(SWITCHES[name].env),
    )
    switches.apply_saved()
    if arguments.command == "set":
        return switches.save({arguments.name: json.loads(arguments.value)})
    return switches.read()


def _json_object(text: str) -> dict[str, object]:
    parsed: object = json.loads(text)
    if not isinstance(parsed, dict):
        raise SettingError("--change : objet JSON attendu")
    return cast("dict[str, object]", parsed)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flux-settings", description="Advanced settings of a machine or a project.")
    parser.add_argument("--prefs", type=Path, default=Path("prefs.json"), help="the prefs file of this machine")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("switches", help="every switch of this machine")

    set_switch = commands.add_parser("set", help="save a switch")
    set_switch.add_argument("name", choices=sorted(SWITCHES))
    set_switch.add_argument("value", help="JSON value: true, 4, 0.5, or null for the default")

    project = commands.add_parser("project", help="the editable part of a project's project.json")
    project.add_argument("project", type=Path)
    project.add_argument("--change", help="JSON object merged into project.json")
    return parser

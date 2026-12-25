"""Ask the open Maya or Houdini to export one department as USD. Both answer the same way."""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flux_runtime.logs import get_logger

from dcc.houdini.client import HoudiniClient
from dcc.maya import maya_connection

log = get_logger(__name__)

_BACKEND = Path(__file__).resolve().parents[1]
_TIMEOUT = 600.0

# Read again at each publish: an open software would keep the code of the FLUX it started with.
_RELOADED = {
    "maya": ("dcc.maya.maya_usd_publish", "dcc.maya.maya_usd_native_export"),
    "houdini": (
        "dcc.houdini.houdini_usd_publish",
        "dcc.houdini.houdini_usd_native_export",
        "dcc.houdini.houdini_usd_materials",
    ),
}


class SoftwareSilentError(Exception):
    """The software does not answer."""


class ExportRefusedError(Exception):
    """The software answered that it cannot export this; the message is for the artist."""


@dataclass(frozen=True)
class DepartmentExport:
    warnings: list[str]
    loaded: list[str]
    """The USD files that the scene had loaded."""


def export_from_maya(
    department: str, nodes: list[str], frame_range: list[float] | None, file: Path, port: int
) -> DepartmentExport:
    """Write *department* in *file* from the Maya on *port*, *nodes* or else its selection.

    Raises SoftwareSilentError, ExportRefusedError.
    """

    def send(code: str) -> str:
        answer = maya_connection.send_command_direct(code, timeout=_TIMEOUT, port=port)
        if answer is None:
            raise SoftwareSilentError("Maya ne répond pas : ouvre Maya avec le bridge FLUX actif.")
        return answer

    return _export("maya", send, department, nodes, frame_range, file)


def export_from_houdini(
    department: str,
    nodes: list[str],
    frame_range: list[float] | None,
    file: Path,
    port: int | None,
    meters_per_unit: float,
) -> DepartmentExport:
    """Like `export_from_maya`, from the Houdini on *port*, None for the one chosen in FLUX.

    Houdini has no unit of its own: the file says the one of the project, *meters_per_unit*.
    """

    def send(code: str) -> str:
        client = HoudiniClient(port=port)
        if not client.is_connected():
            raise SoftwareSilentError("Houdini ne répond pas : ouvre Houdini avec le bridge FLUX actif.")
        return str(client.run(code, timeout=_TIMEOUT).get("error", ""))

    return _export("houdini", send, department, nodes, frame_range, file, meters_per_unit=meters_per_unit)


def _export(
    software: str,
    send: Callable[[str], str],
    department: str,
    nodes: list[str],
    frame_range: list[float] | None,
    file: Path,
    **more: float,
) -> DepartmentExport:
    with tempfile.TemporaryDirectory(prefix="flux_usd_", ignore_cleanup_errors=True) as folder:
        request, answer = Path(folder, "request.json"), Path(folder, "answer.json")
        asked = {"department": department, "nodes": nodes, "frame_range": frame_range, "file": file.as_posix(), **more}
        request.write_text(json.dumps(asked), encoding="utf-8")

        said = send(_code(software, request, answer))
        if not answer.is_file():
            log.error("%s wrote no answer to the USD export: %s", software, said)
            raise ExportRefusedError(f"{software.capitalize()} n'a pas pu exporter : {said or 'erreur inconnue'}")
        reply: dict[str, Any] = json.loads(answer.read_text(encoding="utf-8"))

    if "error" in reply:
        raise ExportRefusedError(reply["error"])
    return DepartmentExport(reply["warnings"], reply["loaded"])


def _code(software: str, request: Path, answer: Path) -> str:
    """One line of Python: the commandPort of Maya takes no more."""
    modules = _RELOADED[software]
    steps = ["import sys", f"sys.path.insert(0, {str(_BACKEND)!r})"]
    for module in modules:
        steps.append(f"sys.modules.pop({module!r}, None)")
    steps.append(f"from {modules[0]} import answer_export")
    steps.append(f"answer_export({request.as_posix()!r}, {answer.as_posix()!r})")
    return "; ".join(steps)

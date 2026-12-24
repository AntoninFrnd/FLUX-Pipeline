"""What the buttons and the window of Maya and Houdini ask the running FLUX, and how its answer reads.

Standard library only: it runs inside both programs. The checks and the naming stay in FLUX.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

NOT_RUNNING = "FLUX n'est pas ouvert : démarre FLUX puis réessaie."
_DEFAULT_PORT = 8765
# An object, or a list for some routes.
_Json = Any

_ASK_TIMEOUT = 5.0
# The software exports the file while FLUX waits for it.
_PUBLISH_TIMEOUT = 900.0


class FluxError(Exception):
    """FLUX did not do it; the message is for the artist."""

    def __init__(self, message: str, detail: object = None) -> None:
        super().__init__(message)
        self.detail = detail


@dataclass(frozen=True)
class Answer:
    """What to show the artist after a publish."""

    published: bool
    lines: list[str]
    needs_reason: bool = False
    """The check only warns: the same publish with a reason passes."""


def guess_scene(scene: str) -> dict[str, Any]:
    """Project and entity (asset or shot) that the scene file is named after, "" where unknown, and the step of each
    department of an asset under "steps". Raises FluxError."""
    return _request("/dcc/publish-usd/guess", query={"scene": scene})


def read_project(project: str) -> dict[str, Any]:
    """Every project under "projects", and the assets, shots and tasks of *project* under "tokens". Raises FluxError."""
    return {"project": project, **_request("/dcc/houdini/importer/tokens", query={"project": project})}


def list_files(software: str, project: str, entity: dict[str, str]) -> dict[str, Any]:
    """What *software* can import of *entity*: "assembled" and "products". Raises FluxError."""
    return _request(f"/dcc-window/{urllib.parse.quote(project)}/files", query={"software": software, **entity})


def list_elements(project: str, shot: dict[str, str]) -> list[str]:
    """The copies of the breakdown that *shot* shows: "hero01". Raises FluxError."""
    route = f"/usd-assembly/{urllib.parse.quote(project)}/shot/{urllib.parse.quote(shot['shot'])}/elements"
    return [element["name"] for element in _request(route, query={"parent": shot["seq"]})]


def send(route: str, body: dict[str, Any]) -> dict[str, Any]:
    """Ask for an import or an export, which FLUX does in this program. Raises FluxError."""
    return _request(route, body=body)


def publish_name(entity: dict[str, str]) -> str:
    """The publish name of *entity* (project, type, name, step, task, variant). Raises FluxError."""
    reply = _request("/dcc/publish-usd/filename", query=entity)
    if not reply.get("ok"):
        raise FluxError(str(reply.get("error")))
    return str(reply["base"])


def publish_usd(software: str, body: dict[str, Any]) -> Answer:
    """Publish a department from *software* ("maya" or "houdini"); never raises, the answer says what happened."""
    try:
        reply = _request(f"/dcc/{software}/publish-usd", body=body)
    except FluxError as exc:
        return _refused(exc)
    return Answer(bool(reply["success"]), _published_lines(reply))


def _refused(error: FluxError) -> Answer:
    detail = cast("str | dict[str, Any] | None", error.detail)
    # Only the check answers with findings; every other refusal is one sentence.
    if detail is None or isinstance(detail, str):
        return Answer(False, [str(error)])
    lines: list[str] = [finding["message"] for finding in detail["findings"]]
    return Answer(False, lines, bool(detail["needs_reason"]))


def _published_lines(reply: dict[str, Any]) -> list[str]:
    """The result first, then every warning: none is left to the log."""
    lines = [f"{reply['version']} : {reply['message']}", *reply["warnings"]]
    lines += [f"Accepté : {finding['message']}" for finding in reply["findings"]]
    component = reply["component"]
    if component is None:
        return lines
    if not component["files"]:
        return lines + [f"L'asset n'est pas assemblé : {finding['message']}" for finding in component["findings"]]
    lines += [f"L'asset garde ses versions d'avant : {waiting}" for waiting in component["waiting"]]
    lines += [f"Asset : {finding['message']}" for finding in component["findings"] if finding["level"] == "warning"]
    return lines


def _port() -> int:
    """The port of the running FLUX, which writes it in its user folder."""
    try:
        port_file = Path(os.environ.get("APPDATA", ""), "FLUX", "backend_port")
        return int(os.environ.get("FLUX_PORT") or port_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _DEFAULT_PORT


def _request(path: str, query: dict[str, str] | None = None, body: dict[str, Any] | None = None) -> _Json:
    url = f"http://127.0.0.1:{_port()}{path}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=_ASK_TIMEOUT if body is None else _PUBLISH_TIMEOUT) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as exc:
        detail = _detail(exc)
        raise FluxError(str(detail), detail) from exc
    except TimeoutError as exc:
        raise FluxError("FLUX n'a pas répondu à temps : regarde dans FLUX si le publish a abouti.") from exc
    except OSError as exc:
        raise FluxError(NOT_RUNNING) from exc


def _detail(error: urllib.error.HTTPError) -> object:
    try:
        return json.loads(error.read())["detail"]
    except (ValueError, KeyError):
        return str(error)

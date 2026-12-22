"""File_mailbox_server.py - FLUX extension bridge through files (template, Flows P6c).

For a soft whose Python has no network (Marvelous Designer had no _socket). FLUX and
this script talk through a folder: %TEMP%/<mailbox> (or FLUX_MD_MAILBOX_ROOT/<mailbox>).
  alive.json   rewritten every second by poll(): {time, pid, version} (FLUX's ping)
  <id>.req     a request written by FLUX, claimed here (renamed <id>.work)
  <id>.resp    the answer, written atomically
Requests: {"cmd": "run", "code": "..."} -> {"ok": true, "result": ...} | {"ok": false, "error"}
FLUX writes <script name>.json next to this file: {"soft", "label", "mailbox"}.
Call poll() from the soft's own timer / idle callback (its main thread), or run
serve_forever() in a thread when the soft allows it.
SECURITY: runs the Python code FLUX sends: same trust as the team's Python nodes.
Stdlib only, Python 3.7+.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import traceback
from typing import Any, Callable, cast  # noqa: UP035  <Python 3.7>

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = "flux-extension-mailbox 1"
_last_beat = [0.0]


def serve_forever(
    extra_globals: dict[str, Any] | None = None,
    soft_version: str = "",
    interval: float = 0.05,
    should_stop: Callable[[], bool] | None = None,
) -> None:
    """Poll until *should_stop* says so, then remove the heartbeat."""
    try:
        while not (should_stop and should_stop()):
            poll(extra_globals, soft_version)
            time.sleep(interval)
    finally:
        stop()


def poll(extra_globals: dict[str, Any] | None = None, soft_version: str = "") -> None:
    """One step: heartbeat (at most once per second) and every pending request."""
    box = mailbox()
    now = time.time()
    if now - _last_beat[0] >= 1.0:
        beat = {"time": now, "pid": os.getpid(), "version": soft_version or VERSION}
        _write_json(os.path.join(box, "alive.json"), beat)
        _last_beat[0] = now

    for name in sorted(os.listdir(box)):
        if name.endswith(".req"):
            _serve_request(box, name, extra_globals, soft_version)


def stop() -> None:
    """Tell FLUX the soft is gone."""
    try:  # noqa: SIM105
        os.remove(os.path.join(mailbox(), "alive.json"))
    except OSError:
        pass


def run_code(code: str, extra_globals: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run the code FLUX sent, its `result` variable is the answer."""
    namespace: dict[str, Any] = {"__name__": "__flux_flows__"}
    namespace.update(extra_globals or {})
    try:
        exec(compile(code, "<flux flow>", "exec"), namespace)
        return {"ok": True, "result": namespace.get("result")}
    except Exception as exc:  # noqa: BLE001  <reported to FLUX>
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()}


def mailbox() -> str:
    """The folder FLUX and this script talk through, created on first use."""
    root = os.environ.get("FLUX_MD_MAILBOX_ROOT") or tempfile.gettempdir()
    path = os.path.join(root, load_config()["mailbox"])
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


def load_config() -> dict[str, Any]:
    """<this script's name>.json (written by FLUX at install, several bridges can share a
    folder), else flux_bridge.json."""
    config: dict[str, Any] = {"soft": "extension", "label": "Extension", "mailbox": "flux_extension_bridge"}
    stem = os.path.splitext(os.path.basename(os.path.abspath(__file__)))[0]
    for name in (stem + ".json", "flux_bridge.json"):
        try:
            with open(os.path.join(HERE, name), encoding="utf-8") as stream:
                config.update(json.load(stream))
            break
        except (OSError, ValueError):
            continue
    return config


def _serve_request(box: str, name: str, extra_globals: dict[str, Any] | None, soft_version: str) -> None:
    """Claim one request by renaming it, answer it, drop the claimed file."""
    request_id = name[:-4]
    work = os.path.join(box, request_id + ".work")
    try:
        os.replace(os.path.join(box, name), work)
    except OSError:
        return

    try:
        with open(work, encoding="utf-8") as stream:
            request: object = json.load(stream)
    except (OSError, ValueError) as exc:
        answer: dict[str, Any] = {"ok": False, "error": f"requete illisible: {exc}"}
    else:
        answer = _answer(request, extra_globals, soft_version)

    _write_json(os.path.join(box, request_id + ".resp"), answer)
    try:  # noqa: SIM105
        os.remove(work)
    except OSError:
        pass


def _answer(request: object, extra_globals: dict[str, Any] | None, soft_version: str) -> dict[str, Any]:
    message: dict[str, Any] = cast("dict[str, Any]", request) if isinstance(request, dict) else {}
    command = message.get("cmd")
    if command == "run":
        return run_code(str(message.get("code") or ""), extra_globals)
    if command == "ping":
        return {"ok": True, "version": soft_version or VERSION}
    return {"ok": False, "error": f"commande inconnue: {command!r}"}


def _write_json(path: str, data: dict[str, Any]) -> None:
    """Atomic write; a result JSON cannot carry is sent as its repr."""
    partial = path + ".tmp"
    try:
        text = json.dumps(data)
    except (TypeError, ValueError):
        data = dict(data)
        data["result"] = repr(data.get("result"))
        text = json.dumps(data)
    with open(partial, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.replace(partial, path)


if __name__ == "__main__":
    # A fake soft from a terminal: python file_mailbox_server.py
    print(f"FLUX extension mailbox in {mailbox()} (Ctrl+C to stop)")  # noqa: T201
    try:  # noqa: SIM105
        serve_forever()
    except KeyboardInterrupt:
        pass

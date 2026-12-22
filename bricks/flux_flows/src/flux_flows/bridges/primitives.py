"""Transport primitives of the Flows (01_ARCHITECTURE §12, 02_NODES §9).

Synchronous (the nodes run them in the FLOWS pool). Each one WRAPS an existing
client, never re-implements a protocol:
  tcp_json_call      dcc/json_bridge.send_json_line (Nuke, Mari, Painter, Designer, ZBrush)
  http_call          dcc/houdini/client.HoudiniClient (get / post)
  command_port_call  dcc/maya/maya_connection.send_command_direct
  file_mailbox_call  dcc/marvelous/client.call (any mailbox folder)
  com_call           win32com (Photoshop style; Windows only)
  scan_ports         core/dcc_instances.scan_instances
  launch             features/launcher/api.launch_dcc (detached: FLUX never closes it)
  ping, wait_ready   the ping of each soft, wait_ready = ping with backoff until the timeout
Failures raise BridgeError with a message the artist can read.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from dcc import api as dcc_api

from flux_flows.bridges import softs
from flux_flows.ports import plugged_ports

LOCAL_HOST = "127.0.0.1"

# A bridge answer, or one scanned instance: plain JSON objects.
Response = dict[str, Any]


class BridgeError(Exception):
    """A transport failure, message shown on the node."""



def tcp_json_call(port: int, payload: Response, *, host: str = LOCAL_HOST, timeout: float = 60.0,
                  raise_on_error: bool = True) -> Response:
    """One JSON line to a TCP bridge, its JSON answer."""
    resp = dcc_api.send_json_line(host, int(port), dict(payload), float(timeout))
    return _check(resp, f"TCP {host}:{port}") if raise_on_error else resp


def http_call(port: int, path: str, body: Response | None = None, *, method: str = "POST", timeout: float = 60.0,
              raise_on_error: bool = True) -> Response:
    """GET or POST on a Houdini style HTTP bridge (HoudiniClient transport)."""
    if not str(path).startswith("/"):
        raise BridgeError(f"chemin HTTP `{path}` : doit commencer par /")
    client = cast(Any, dcc_api.houdini_session(int(port)))
    if str(method).upper() == "GET":
        resp: Response = client.get(path, timeout=float(timeout))
    else:
        resp = client.post(path, dict(body or {}), timeout=float(timeout))
    return _check(resp, f"HTTP {port}{path}") if raise_on_error else resp


def command_port_call(port: int, code: str, *, timeout: float = 60.0) -> str:
    """Python code to a Maya commandPort, its raw answer (str)."""
    resp = dcc_api.maya_send_command(str(code), timeout=float(timeout), port=int(port))
    if resp is None:
        raise BridgeError(f"commandPort {port} : pas de reponse (Maya ferme ou commandPort inactif)")
    return str(resp).strip().strip("\x00")


def file_mailbox_call(payload: Response, *, mailbox_dir: str | None = None, timeout: float = 60.0,
                      raise_on_error: bool = True) -> Response:
    """One request through a file mailbox (Marvelous protocol). mailbox_dir None = Marvelous'."""
    box = Path(mailbox_dir) if mailbox_dir else None
    resp = dcc_api.marvelous_call(dict(payload), float(timeout), box=box)
    return _check(resp, "boite a fichiers") if raise_on_error else resp


def com_call(prog_id: str, method: str, args: Response | None = None) -> object:
    """Call *method* of the running COM object *prog_id* (never starts the application)."""
    try:
        import pythoncom  # noqa: PLC0415  # pyright: ignore[reportMissingModuleSource]  <pywin32, Windows only>
        import win32com.client  # noqa: PLC0415  # pyright: ignore[reportMissingModuleSource]
    except ImportError:
        raise BridgeError("COM indisponible : Windows et pywin32 requis") from None
    com = cast(Any, pythoncom)
    com.CoInitialize()
    try:
        try:
            app = cast(Any, win32com.client).GetActiveObject(prog_id)
        except Exception as exc:  # noqa: BLE001  <pywintypes.com_error>
            raise BridgeError(f"{prog_id} n'est pas ouvert : {exc}") from None
        target = getattr(app, method, None)
        if target is None:
            raise BridgeError(f"{prog_id} n'a pas de methode `{method}`")
        return target(**(args or {})) if callable(target) else target
    finally:
        com.CoUninitialize()


def scan_ports(soft: str) -> list[Response]:
    """Running instances of *soft*: {id, dcc, port, connected, pid, ...}."""
    spec = softs.get(soft)
    if not spec.extension:
        return dcc_api.scan_instances(spec.dcc_key)

    # An extension bridge is not in the host's port table: ping it ourselves.
    if spec.transport == "file_mailbox":
        answer = ping(spec.soft)
        if not answer.get("ok"):
            return []
        return [{"id": f"{spec.soft}:mailbox", "dcc": spec.soft, "port": None, "pid": answer.get("pid")}]

    found: list[Response] = []
    for port in softs.port_range(spec.soft):
        if ping(spec.soft, port).get("ok"):
            found.append({"id": f"{spec.soft}:{port}", "dcc": spec.soft, "port": port, "pid": None})
    return found


def launch(soft: str, scene: str | None = None) -> bool:
    """Start *soft* detached from FLUX (optionally on *scene*). False when no exe is found."""
    spec = softs.get(soft)
    programs = plugged_ports().programs
    if not spec.extension:
        return programs.launch_dcc(spec.launcher_key, scene or None)

    from flux_flows.bridges import extension  # noqa: PLC0415  <import cycle: extension needs softs>

    exe = extension.find_exe(cast("extension.Extension", extension.get(spec.soft)))
    return bool(exe) and programs.launch_exe(exe, scene or None, spec.label)


def ping(soft: str, port: int | None = None) -> Response:
    """{ok, version} of the bridge of *soft* on *port* (default: base port). Never raises."""
    spec = softs.get(soft)
    port = int(port) if port else softs.port_range(soft).start
    try:
        if spec.transport == "http":
            resp = http_call(port, "/ping", method="GET", timeout=3.0, raise_on_error=False)
            return {"ok": resp.get("ok") is True, "version": str(resp.get("version") or ""), "port": port}
        if spec.transport == "command_port":
            code = "__import__('maya.cmds', fromlist=['cmds']).about(version=True)"
            version = command_port_call(port, code, timeout=3.0)
            return {"ok": True, "version": version, "port": port}
        if spec.transport == "tcp_json":
            timeout = 0.5 if spec.extension else 2.0
            resp = tcp_json_call(port, spec.ping, timeout=timeout, raise_on_error=False)
            ok = resp.get("ok") is True or resp.get("status") == "ok" or resp.get("pong") is True
            return {"ok": bool(ok), "version": str(resp.get("version") or ""), "port": port}
        if spec.transport == "file_mailbox":
            return _mailbox_ping(spec, port)
    except BridgeError as exc:
        return {"ok": False, "version": "", "port": port, "error": str(exc)}
    return {"ok": False, "version": "", "port": port, "error": f"transport {spec.transport} sans ping"}


def wait_ready(soft: str, port: int | None = None, *, timeout: float = 60.0, poll: float = 1.0,
               cancelled: threading.Event | None = None, ping_fn: Callable[..., Response] | None = None,
               sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
               any_port: bool = False) -> Response:
    """Ping until the bridge answers (backoff from *poll* to 5 s).

    *any_port* takes the first port of the soft's range that answers: a soft just launched
    picks a free port.
    """
    ping_fn = ping_fn or ping
    end = clock() + float(timeout)
    delay = max(0.05, float(poll))
    ports = list(softs.port_range(soft)) if any_port or not port else [int(port)]
    last: Response = {}
    while True:
        if cancelled is not None and cancelled.is_set():
            raise BridgeError("annule")

        for candidate in ports:
            last = ping_fn(soft, candidate)
            if last.get("ok"):
                return last

        if clock() >= end:
            reason = f" ({last.get('error')})" if last.get("error") else ""
            raise BridgeError(f"{softs.get(soft).label} ne repond pas apres {timeout:g} s" + reason)
        sleep(min(delay, max(0.0, end - clock())))
        delay = min(delay * 1.5, 5.0)


def _mailbox_ping(spec: softs.Soft, port: int) -> Response:
    """A file mailbox has no socket: it is alive when its heartbeat file is fresh."""
    box = dcc_api.marvelous_mailbox_dir(spec.mailbox) if spec.mailbox else None
    beat = dcc_api.marvelous_heartbeat(box)
    info = beat or {}
    return {"ok": beat is not None, "version": str(info.get("version") or ""), "port": port, "pid": info.get("pid")}


def _check(resp: object, what: str) -> Response:
    if not isinstance(resp, dict):
        raise BridgeError(f"{what} : reponse illisible")

    answer = cast(Response, resp)
    failed = answer.get("ok") is False or ("error" in answer and answer.get("ok") is not True)
    if failed:
        raise BridgeError(f"{what} : {answer.get('error') or 'echec'}")
    return answer

"""The ``session[<soft>]`` value of the Flows (02_NODES §8, A12).

A session is ONE instance of a soft a flow talks to. Contract shared by every kind:
  run(code, timeout) -> {"ok": True, "result": <value of `result`>} | {"ok": False, "error"}
  close()            only a headless worker is really closed (FLUX never closes a live soft)
The dcc.* nodes only see this contract: the same flow works live and headless.

  HoudiniLiveSession  HoudiniClient(port) of flux_houdini_server (HTTP /run, hou.ui thread)
  MayaLiveSession     commandPort: the code runs in a namespace with `cmds`, its `result`
                      comes back through a JSON file (the commandPort answer is truncated
                      to 64 KB and decoded with the system locale: base64 both ways)
  TcpJsonSession      Nuke style bridges {"cmd": "run", "code"} (P6b)
  headless.WorkerSession  hython / mayapy worker (headless.py)

connect_live() implements the Instance node of 02 §8: pick (active, scene, pid), then
live_connect_only (error) or live_connect_or_open (launch then wait_ready).
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from dcc import api as dcc_api

from flux_flows.bridges import primitives, softs
from flux_flows.bridges.primitives import BridgeError, Response

# No farm mode: work sent to the farm goes through the Dispatcher nodes.
MODES = ("live_connect_or_open", "live_connect_only", "headless")
PICKS = ("active", "scene", "pid")
DEFAULT_WAIT_S = 60.0


class Session:
    """One instance of a soft, live or headless: the only contract the dcc.* nodes see."""

    soft: str = ""
    mode: str = "live"  # live | headless
    port: int | None = None
    pid: int | None = None
    scene: str = ""
    version: str = ""

    def run(self, code: str, timeout: float = 600.0) -> Response:
        """{"ok": True, "result": <value of `result`>} or {"ok": False, "error"}."""
        raise NotImplementedError

    def close(self) -> None:
        """A live soft is never closed by FLUX."""

    @property
    def live(self) -> bool:
        return self.mode == "live"

    @property
    def label(self) -> str:
        where = f" pid {self.pid}" if self.pid else ""
        if self.port:
            where = f":{self.port}"
        kind = "Live" if self.live else "Headless"
        return f"{softs.get(self.soft).label}{where} ({kind})"

    def to_dict(self) -> Response:
        return {
            "soft": self.soft,
            "mode": self.mode,
            "port": self.port,
            "pid": self.pid,
            "scene": self.scene,
            "version": self.version,
        }

    def __repr__(self) -> str:  # what a link preview shows
        return f"<session {self.label}{' ' + self.scene if self.scene else ''}>"

    def call(self, code: str, timeout: float = 600.0) -> object:
        """run() that raises BridgeError on failure and returns ``result``."""
        resp = self.run(code, timeout)
        if not isinstance(resp, dict) or not resp.get("ok"):
            raise BridgeError(str((resp or {}).get("error") or "le logiciel a refuse le code"))
        return resp.get("result")


class HoudiniLiveSession(Session):
    """A running Houdini, through the HTTP server of FLUX (the code runs in its UI thread)."""

    soft = "houdini"

    def __init__(self, port: int, *, pid: int | None = None, client: object = None) -> None:
        self.port, self.pid = int(port), pid
        self.client = cast(Any, client or dcc_api.houdini_session(self.port))

    def run(self, code: str, timeout: float = 600.0) -> Response:
        return self.client.run(code, timeout=timeout)

    def state(self) -> Response:
        return self.client.state()


_MAYA_WRAPPER = """
import json as _json, traceback as _tb
_flux_ns = {"__name__": "__flux_flows__", "cmds": __import__("maya.cmds", fromlist=["cmds"])}
try:
    exec(compile(%(code)r, "<flux flow>", "exec"), _flux_ns)
    _flux_out = {"ok": True, "result": _flux_ns.get("result")}
except Exception as _exc:
    _flux_out = {"ok": False, "error": "%%s: %%s" %% (type(_exc).__name__, _exc), "trace": _tb.format_exc()}
try:
    _flux_text = _json.dumps(_flux_out)
except (TypeError, ValueError):
    _flux_text = _json.dumps({"ok": _flux_out["ok"], "result": repr(_flux_out.get("result")),
                              "error": _flux_out.get("error")})
with open(%(out)r, "w", encoding="utf-8") as _fh:
    _fh.write(_flux_text)
"""


def maya_wrapped(code: str, out_path: str) -> str:
    """One commandPort line that runs *code* in Maya and writes {ok, result | error} to *out_path*."""
    body = _MAYA_WRAPPER % {"code": str(code), "out": str(out_path).replace("\\", "/")}
    encoded = base64.b64encode(body.encode("utf-8")).decode("ascii")
    return f"import base64 as _b64; exec(_b64.b64decode('{encoded}').decode('utf-8'))"


class MayaLiveSession(Session):
    """A running Maya, through its commandPort.

    The answer of the commandPort is truncated to 64 KB and decoded with the system locale,
    so the result comes back through a JSON file and the code goes in base64.
    """

    soft = "maya"

    def __init__(self, port: int, *, pid: int | None = None, send: Callable[..., str | None] | None = None) -> None:
        self.port, self.pid = int(port), pid
        self._send = send

    def run(self, code: str, timeout: float = 600.0) -> Response:
        send = self._send
        if send is None:
            send = dcc_api.maya_send_command

        folder = tempfile.mkdtemp(prefix="flux_flows_maya_")
        out = os.path.join(folder, "result.json")
        try:
            answer = send(maya_wrapped(code, out), timeout=float(timeout), port=self.port)
            if answer is None:
                return {"ok": False, "error": f"Maya :{self.port} ne repond pas (commandPort)"}
            try:
                return json.loads(Path(out).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {"ok": False, "error": f"Maya n'a rendu aucun resultat ({str(answer)[:200]})"}
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TcpJsonSession(Session):
    """Bridges that run code with {"cmd": "run", "code"} (Nuke)."""

    def __init__(self, soft: str, port: int, *, pid: int | None = None) -> None:
        self.soft, self.port, self.pid = soft, int(port), pid

    def run(self, code: str, timeout: float = 600.0) -> Response:
        payload = {"cmd": "run", "code": code}
        return primitives.tcp_json_call(cast(int, self.port), payload, timeout=timeout, raise_on_error=False)


# Softs whose bridge got the `run` action, gated by the machine secret.
RUN_SOFTS = {"painter", "mari", "zbrush", "designer", "marvelous"}


class ClientSession(Session):
    """Bridges driven through their client (Painter, Designer, Mari, ZBrush, Marvelous).

    The nodes call their client on this port. run() goes through the bridge's `run` action
    where it exists (RUN_SOFTS), else it is refused rather than inventing a command.
    """

    def __init__(self, soft: str, port: int | None, *, pid: int | None = None) -> None:
        self.soft, self.port, self.pid = soft, int(port) if port else None, pid

    def run(self, code: str, timeout: float = 600.0) -> Response:
        if self.soft not in RUN_SOFTS:
            label = softs.get(self.soft).label
            error = f"{label} n'execute pas de code (commande a ajouter au bridge, a etudier)"
            return {"ok": False, "error": error}

        from flux_flows.nodes.dcc_softs import client_for  # noqa: PLC0415  <the nodes build on the bridges>

        request = {"action": "run", "code": code, "secret": dcc_api.bridge_secret(), "timeout": timeout}
        resp: Response = client_for(self, self.soft).verb(request, timeout + 10.0)
        if isinstance(resp, dict) and not resp.get("ok") and not resp.get("error"):
            resp = {**resp, "error": resp.get("msg") or "le logiciel a refuse le code"}
        return resp


class MailboxSession(Session):
    """An extension bridge on a file mailbox (template file_mailbox_server.py)."""

    def __init__(self, soft: str, mailbox: str, *, pid: int | None = None) -> None:
        self.soft, self.mailbox, self.port, self.pid = soft, mailbox, None, pid

    def run(self, code: str, timeout: float = 600.0) -> Response:
        folder = str(dcc_api.marvelous_mailbox_dir(self.mailbox))
        payload = {"cmd": "run", "code": code}
        return primitives.file_mailbox_call(payload, mailbox_dir=folder, timeout=timeout, raise_on_error=False)


class HttpRunSession(Session):
    """An extension bridge on HTTP (POST /run {"code"}, the Houdini server's protocol)."""

    def __init__(self, soft: str, port: int, *, pid: int | None = None) -> None:
        self.soft, self.port, self.pid = soft, int(port), pid

    def run(self, code: str, timeout: float = 600.0) -> Response:
        port = cast(int, self.port)
        return primitives.http_call(port, "/run", {"code": code}, timeout=timeout, raise_on_error=False)


_LIVE: dict[str, type[HoudiniLiveSession] | type[MayaLiveSession]] = {
    "houdini": HoudiniLiveSession,
    "maya": MayaLiveSession,
}


def live_session(soft: str, port: int | None, pid: int | None = None) -> Session:
    """The session class that speaks the protocol of *soft*."""
    spec = softs.get(soft)
    # Only the softs without a socket accept no port; the others fail on it as before.
    number = cast(int, port)
    cls = _LIVE.get(spec.soft)
    if cls is not None:
        return cls(number, pid=pid)
    if spec.soft == "nuke" or (spec.extension and spec.transport == "tcp_json"):
        return TcpJsonSession(spec.soft, number, pid=pid)
    if spec.extension and spec.transport == "file_mailbox":
        return MailboxSession(spec.soft, spec.mailbox or f"flux_{spec.soft}_bridge", pid=pid)
    if spec.extension and spec.transport == "http":
        return HttpRunSession(spec.soft, number, pid=pid)
    return ClientSession(spec.soft, port, pid=pid)


def scene_of(soft: str, port: int) -> str:
    """The scene open in an instance, "" when it cannot say."""
    try:
        return str(dcc_api.instance_context(softs.get(soft).dcc_key, int(port)).get("scene") or "")
    except Exception:  # noqa: BLE001  <a label is best effort>
        return ""


def find_instance(
    soft: str,
    *,
    pick: str = "active",
    scene: str = "",
    pid: object = None,
    instances: list[Response] | None = None,
    scene_fn: Callable[[str, int], str] = scene_of,
) -> Response | None:
    """The running instance a flow targets, or None.

    ``active`` is the one chosen in FLUX, ``scene`` the one whose open scene is *scene*,
    ``pid`` the process with that id.
    """
    spec = softs.get(soft)
    if spec.transport == "file_mailbox" and instances is None and not spec.extension:
        # One mailbox, one instance: alive when the bridge beats (Marvelous).
        answer = primitives.ping(spec.soft)
        return {"port": None, "pid": answer.get("pid")} if answer.get("ok") else None

    found = instances if instances is not None else primitives.scan_ports(spec.soft)
    if not found:
        return None

    if pick == "pid":
        try:
            wanted = int(cast(int, pid))
        except (TypeError, ValueError):
            raise BridgeError("pick pid : renseigne `pid`") from None
        for instance in found:
            if instance.get("pid") == wanted:
                return instance
        return None

    if pick == "scene":
        if not scene:
            raise BridgeError("pick scene : relie ou saisis `scene`")
        for instance in found:
            if _same_path(scene_fn(spec.soft, int(instance["port"])), scene):
                return instance
        return None

    if spec.extension:  # no instance chosen in FLUX for an extension: the first one
        return found[0]
    try:
        port = dcc_api.resolve_instance_port(spec.dcc_key, found)
    except dcc_api.InstanceLostError as exc:
        raise BridgeError(str(exc)) from None
    for instance in found:
        if int(instance["port"]) == int(port):
            return instance
    return found[0]


def connect_live(
    soft: str,
    *,
    mode: str = "live_connect_or_open",
    pick: str = "active",
    scene: str = "",
    pid: object = None,
    wait_s: float = DEFAULT_WAIT_S,
    cancelled: threading.Event | None = None,
    log: Callable[[str], None] = lambda text: None,
) -> Session:
    """The Instance node, live modes: connect to the instance if it exists, else open the
    soft (with *scene*) and wait for its bridge."""
    spec = softs.get(soft)
    instance = find_instance(spec.soft, pick=pick, scene=scene, pid=pid)
    if instance is None:
        if mode == "live_connect_only":
            picked = f" (pick {pick})" if pick != "active" else ""
            raise BridgeError(f"aucune instance {spec.label} ouverte" + picked)
        if pick == "pid":
            raise BridgeError(f"aucun {spec.label} avec le pid {pid}")

        log(f"ouvre {spec.label}" + (f" avec {scene}" if scene else ""))
        if not primitives.launch(spec.soft, scene or None):
            raise BridgeError(f"{spec.label} : executable introuvable (Parametres > Logiciels)")
        ready = primitives.wait_ready(spec.soft, None, timeout=wait_s, cancelled=cancelled, any_port=True)
        instance = {"port": ready["port"] if spec.transport != "file_mailbox" else None, "pid": None}

    session = live_session(spec.soft, instance.get("port"), instance.get("pid"))
    answer = primitives.ping(spec.soft, session.port)
    if not answer.get("ok"):
        raise BridgeError(f"{spec.label} :{session.port} ne repond pas ({answer.get('error') or 'bridge absent'})")
    session.version = answer.get("version") or ""
    session.scene = scene_of(spec.soft, session.port) if session.port else ""
    log(f"connecte a {session.label}")
    return session


def _same_path(first: str, second: str) -> bool:
    if not first or not second:
        return False
    return _normalized(first) == _normalized(second)


def _normalized(path: str) -> str:
    return os.path.normcase(os.path.normpath(str(path).replace("\\", "/")))

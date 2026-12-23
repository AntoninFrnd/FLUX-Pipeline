"""Tcp_json_server.py - FLUX extension bridge, TCP JSON (template, Flows P6c).

Copy into config/extensions/bridges/<soft>/dcc_side/, adapt the bottom of the file to
the soft (how it starts the script, which thread runs the code), list it in bridge.yml
(install.files). FLUX writes <script name>.json next to it at install time:
  {"soft": "max", "label": "3ds Max", "port_base": 7100, "port_count": 8}

Protocol (one JSON object per line, one request per connection, 127.0.0.1 only):
  {"cmd": "ping"}                -> {"ok": true, "version": "...", "soft": "..."}
  {"cmd": "run", "code": "..."}  -> {"ok": true, "result": <value of `result`>}
                                    | {"ok": false, "error": "...", "trace": "..."}
SECURITY: this script runs the Python code FLUX sends. It has the same trust as the
team's Python nodes; it only listens on 127.0.0.1 (never on the network).
Stdlib only, Python 3.7+ (the oldest Python of the softs this template targets).
"""

from __future__ import annotations

import json
import os
import socket
import threading
import traceback
from typing import Any, Callable, cast  # noqa: UP035  <Python 3.7>

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = "flux-extension-bridge 1"


class Bridge:
    """``executor(fn)`` runs fn() where the soft allows its API (default: right here);
    ``extra_globals`` are given to the code (e.g. {"rt": pymxs.runtime})."""

    def __init__(
        self,
        executor: Callable[[Callable[[], None]], object] | None = None,
        extra_globals: dict[str, Any] | None = None,
        soft_version: str = "",
    ) -> None:
        self.cfg = load_config()
        self.executor = executor or _run_here
        self.extra_globals: dict[str, Any] = dict(extra_globals or {})
        self.soft_version = soft_version
        self.port: int | None = None
        self._sock: socket.socket | None = None
        self._stop = threading.Event()

    def start(self) -> int:
        """Listen on the first free port of the range (127.0.0.1). Returns the port."""
        base, count = int(self.cfg["port_base"]), int(self.cfg["port_count"])
        for port in range(base, base + count):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                sock.close()
                continue
            sock.listen(4)
            sock.settimeout(0.5)
            self._sock, self.port = sock, port
            thread = threading.Thread(target=self._loop, name="flux-extension-bridge")
            thread.daemon = True
            thread.start()
            return port
        raise RuntimeError(f"aucun port libre dans {base}..{base + count - 1}")

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:  # noqa: SIM105
                self._sock.close()
            except OSError:
                pass

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        """The answer to one request of the protocol."""
        command = request.get("cmd")
        if command == "ping":
            return {"ok": True, "version": self.soft_version or VERSION, "soft": self.cfg.get("soft")}
        if command == "run":
            return self._run(str(request.get("code") or ""))
        return {"ok": False, "error": f"commande inconnue: {command!r}"}

    def _loop(self) -> None:
        sock = cast(socket.socket, self._sock)
        while not self._stop.is_set():
            try:
                connection, _address = sock.accept()
            except socket.timeout:  # noqa: UP041  <not TimeoutError before Python 3.10>
                continue
            except OSError:
                break
            threading.Thread(target=self._serve, args=(connection,)).start()

    def _serve(self, connection: socket.socket) -> None:
        try:
            connection.settimeout(600)
            received = b""
            while b"\n" not in received:
                chunk = connection.recv(65536)
                if not chunk:
                    break
                received += chunk
            try:
                request: object = json.loads(received.split(b"\n")[0].decode("utf-8"))
                message = cast("dict[str, Any]", request) if isinstance(request, dict) else {}
                response = self.handle(message)
            except ValueError as exc:
                response = {"ok": False, "error": f"requete illisible: {exc}"}
            connection.sendall((_dumps(response) + "\n").encode("utf-8"))
        except OSError:
            pass
        finally:
            try:  # noqa: SIM105
                connection.close()
            except OSError:
                pass

    def _run(self, code: str) -> dict[str, Any]:
        outcome: dict[str, dict[str, Any]] = {}

        def job() -> None:
            namespace: dict[str, Any] = {"__name__": "__flux_flows__"}
            namespace.update(self.extra_globals)
            try:
                exec(compile(code, "<flux flow>", "exec"), namespace)
                outcome["out"] = {"ok": True, "result": namespace.get("result")}
            except Exception as exc:  # noqa: BLE001  <reported to FLUX>
                error = f"{type(exc).__name__}: {exc}"
                outcome["out"] = {"ok": False, "error": error, "trace": traceback.format_exc()}

        self.executor(job)
        return outcome.get("out") or {"ok": False, "error": "le code n'a pas ete execute"}


def start(
    executor: Callable[[Callable[[], None]], object] | None = None,
    extra_globals: dict[str, Any] | None = None,
    soft_version: str = "",
) -> Bridge:
    """Start a bridge and return it, for the soft's own startup script."""
    bridge = Bridge(executor, extra_globals, soft_version)
    bridge.start()
    return bridge


def _run_here(job: Callable[[], None]) -> object:
    job()
    return None


def load_config() -> dict[str, Any]:
    """<this script's name>.json (written by FLUX at install, several bridges can share a
    folder), else flux_bridge.json."""
    config: dict[str, Any] = {"soft": "extension", "label": "Extension", "port_base": 7100, "port_count": 8}
    stem = os.path.splitext(os.path.basename(os.path.abspath(__file__)))[0]
    for name in (stem + ".json", "flux_bridge.json"):
        try:
            with open(os.path.join(HERE, name), encoding="utf-8") as stream:
                config.update(json.load(stream))
            break
        except (OSError, ValueError):
            continue
    return config


def _dumps(data: dict[str, Any]) -> str:
    """A result JSON cannot carry is sent as its repr."""
    try:
        return json.dumps(data)
    except (TypeError, ValueError):
        data = dict(data)
        data["result"] = repr(data.get("result"))
        return json.dumps(data)


if __name__ == "__main__":
    # A fake soft from a terminal (live check without the soft): python tcp_json_server.py
    import time

    running = start()
    print(f"FLUX extension bridge on 127.0.0.1:{running.port} (Ctrl+C to stop)")  # noqa: T201
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        running.stop()

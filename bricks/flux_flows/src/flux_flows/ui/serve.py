"""The Flows routes in their own small server, without the FLUX backend (ADR 0099 point 1, 0101 point 3).

These routes write flows and run code, so two rules hold whatever the options: the server listens on this machine
only (127.0.0.1), and every request goes through the guard of the host, the one of the FLUX backend for `flux flows
serve`. Without a guard it does not start. It never stops a program that holds a port: it takes another one and
writes it in the port file. Needs fastapi and uvicorn (the `serve` extra), so cli.py imports this module on use.
"""

from __future__ import annotations

import os
import socket
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from flux_flows.services import scheduler
from flux_flows.core.ports import ApiGuard, PortsNotPluggedError, plugged_ports
from flux_flows.ui.router import router

HOST = "127.0.0.1"
DEFAULT_PORT = 8765  # the port of the FLUX backend, which the DCC tools know
PREFIX = "/flows"


class ServeError(Exception):
    """The server cannot start: no guard, or the asked port is taken."""


def serve(port: int | None = None, *, with_scheduler: bool = False) -> None:
    """Serve the routes until Ctrl+C. *port* None = 8765 when free, else any free one; 0 = any free one.

    *with_scheduler* also runs the active flows of the team here, under the lock shared between workstations.
    """
    guard = host_guard()
    listener = open_listener(port)
    taken_port = listener.getsockname()[1]
    port_file = port_file_path()
    config = uvicorn.Config(build_app(guard, with_scheduler=with_scheduler), log_config=None)

    try:
        port_file.parent.mkdir(parents=True, exist_ok=True)
        port_file.write_text(str(taken_port), encoding="utf-8")
        sys.stderr.write(f"Flows: http://{HOST}:{taken_port}{PREFIX} (Ctrl+C to stop)\n")
        sys.stderr.flush()
        uvicorn.Server(config).run(sockets=[listener])
    except KeyboardInterrupt:
        pass  # uvicorn has already closed the connections, then hands the Ctrl+C back
    finally:
        listener.close()
        forget_port(port_file, taken_port)


def host_guard() -> ApiGuard:
    """The guard the host plugged; ServeError without one."""
    try:
        guard = plugged_ports().guard
    except PortsNotPluggedError as exc:
        raise ServeError(f"{exc}. Use `flux flows serve`, which plugs FLUX.") from exc
    if guard is None:
        raise ServeError("The host plugged no API guard: these routes run code, they are not served without one.")
    return guard


def open_listener(port: int | None) -> socket.socket:
    """A socket bound to this machine only; ServeError when the asked *port* is taken."""
    if port is not None:
        return _bind(port)
    try:
        return _bind(DEFAULT_PORT)
    except ServeError:
        return _bind(0)


def _bind(port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        # Windows would otherwise let another program listen on the same port and receive the token.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        listener.bind((HOST, port))
    except (OSError, OverflowError) as exc:
        listener.close()
        raise ServeError(f"Port {port} not available on {HOST}: {exc}") from exc
    return listener


def build_app(guard: ApiGuard, *, with_scheduler: bool = False) -> FastAPI:
    """The app: the Flows routes behind *guard*, no documentation page."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
        if with_scheduler:
            scheduler.start()
        yield
        await scheduler.stop()

    app = FastAPI(title="FLUX Flows", lifespan=lifespan, openapi_url=None)
    app.include_router(router, prefix=PREFIX, tags=["Flows"])
    app.add_middleware(guard)
    return app


def port_file_path() -> Path:
    """Where the port in use is written, beside the one of the FLUX backend (never the same file)."""
    return Path(os.environ.get("APPDATA") or Path.home()) / "FLUX" / "flows_port"


def forget_port(port_file: Path, port: int) -> None:
    """Remove the port file, unless a server started later has written its own port in it."""
    try:
        if port_file.read_text(encoding="utf-8") == str(port):
            port_file.unlink()
    except OSError:
        pass  # already removed, or held by a reader: the next server overwrites it

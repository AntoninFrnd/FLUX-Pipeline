# main.py — FLUX FastAPI sidecar entry point.
# Launched by Electron at startup; listens on 127.0.0.1:8765.

from __future__ import annotations

import importlib
import logging
import os
import sys
import time
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from typing import Any, cast

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

# Ensure backend/ is on sys.path when run directly
sys.path.insert(0, os.path.dirname(__file__))

# FLUX uninstaller (packaging/installer.nsh, customUnInstall): remove what FLUX added to
# the DCCs, then exit without starting the server. See features/system/api.py.
if "--uninstall-cleanup" in sys.argv:
    from features.system.api import run_cleanup_cli

    sys.exit(run_cleanup_cli())

# Headless Discord bot host: started at Windows logon from the Startup
# shortcut, no HTTP, no window. Exits before the port file and the app are set up.
if "--discord-bot" in sys.argv:
    from features.notify.api import run_discord_bot_cli

    sys.exit(run_discord_bot_cli())

from brick_table import ROUTERS
from core import api_auth, config
from core.api_auth import ApiAuthMiddleware
from core.constants import APP_VERSION
from features.production.api import invalidate_scan_cache
from features.publisher.api import PublishError
from flux_runtime.logs import get_logger

log = get_logger("main")

PORT = int(os.environ.get("FLUX_PORT", 8765))

# Persist port so Houdini HDAs can discover it without importing backend modules
try:
    import pathlib as _pl

    _port_file = _pl.Path(os.environ.get("APPDATA", ""), "FLUX", "backend_port")
    _port_file.parent.mkdir(parents=True, exist_ok=True)
    _port_file.write_text(str(PORT))
except Exception:  # noqa: BLE001 - discovery is a convenience, startup goes on
    pass


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    log.info("[FLUX] Backend starting on port %d", PORT)
    saved_user = config.get("username")
    if saved_user:
        # Renamed on another machine (aliases): follow the new name.
        from features.accounts.api import follow_rename  # noqa: PLC0415 - loaded at its step

        renamed = follow_rename(saved_user)
        if renamed != saved_user:
            saved_user = renamed
            config.set("username", saved_user)
            try:
                from core import paths as _paths  # noqa: PLC0415 - loaded at its step

                _paths.set_config_username(cast("str", saved_user))
            except (OSError, RuntimeError):
                pass
        config.set_current_user(cast("str", saved_user))
        log.info("[FLUX] Active user: %s", saved_user)
    # Self-heal frozen installs whose config.json drifted from prefs.json (older
    # wizard wrote username only to prefs.json, leaving is_first_launch stuck at
    # True and the front-end looping through the first-launch wizard forever).
    try:
        from core import paths  # noqa: PLC0415 - loaded at its step

        if saved_user and not paths.get_config_username():
            paths.set_config_username(saved_user)
            log.info("[FLUX] Mirrored username to config.json (self-heal)")
        saved_workspace = config.get("workspace")
        if saved_workspace and not paths.get_flux_root():
            paths.set_flux_root(saved_workspace)
            log.info("[FLUX] Mirrored workspace to config.json (self-heal)")
    except Exception as exc:  # noqa: BLE001 - never block startup on a bootstrap hiccup
        log.warning("[FLUX] Bootstrap self-heal skipped: %s", exc)
    # Publish switches saved in "Parametres avances" (N8) -> env of this process.
    try:
        from features.settings.api import apply_saved_switches  # noqa: PLC0415 - loaded at its step

        applied = apply_saved_switches()
        if applied:
            log.info("[FLUX] Advanced switches applied: %s", applied)
    except Exception as exc:  # noqa: BLE001 - never block startup on a prefs hiccup
        log.warning("[FLUX] Advanced switches skipped: %s", exc)
    # The manual ships with each FLUX version into FLUX_DOC; the old copy in
    # FLUX_UPDATE (next to the installers) is removed.
    try:
        from features.system.api import ensure_manual_in_flux_root  # noqa: PLC0415 - loaded at its step

        ensure_manual_in_flux_root()
    except Exception as exc:  # noqa: BLE001 - never block startup on a manual copy hiccup
        log.warning("[FLUX] Manual copy skipped: %s", exc)
    # Keep the Maya shelf / autostart in sync with this FLUX. Houdini HDAs are only
    # ever (re)built live from source (Shelf Manager or Houdini autostart): FLUX no
    # longer ships .hda files, whose old copies used to overwrite fresh builds.
    try:
        from features.shelf_manager.api import reconcile_installed_dccs  # noqa: PLC0415 - loaded at its step

        updated = reconcile_installed_dccs()
        if updated.get("maya") or updated.get("houdini"):
            log.info("[FLUX] DCC auto-update: %s", updated)
    except Exception as exc:  # noqa: BLE001 - never block startup on a reconcile hiccup
        log.warning("[FLUX] DCC auto-update skipped: %s", exc)
    # Flows (P5): the only background task of the backend. Active flows, host
    # lock between workstations, schedule / new_file / when / scene_opened / on_publish.
    # FLUX_FLOWS_SCHEDULER=0 turns it off. Electron may kill the sidecar without the
    # teardown below: the host lock then expires by itself (60 s).
    # The node packs of the bricks, named before any flow loads.
    try:
        from node_packs import plug_node_packs  # noqa: PLC0415 - loaded at its step

        plug_node_packs()
    except Exception as exc:  # noqa: BLE001 - never block startup on a node pack
        log.warning("[FLUX] Flows node packs skipped: %s", exc)
    try:
        from flux_flows.services import scheduler as flows_scheduler  # noqa: PLC0415 - loaded at its step

        flows_scheduler.start()
    except Exception as exc:  # noqa: BLE001 - never block startup on the Flows scheduler
        log.warning("[FLUX] Flows scheduler skipped: %s", exc)
    # Phone notify: resend what a previous run left in the local queue. The
    # worker thread only lives while the queue has items. FLUX_NOTIFY=0 turns it off.
    try:
        from features.notify.api import kick_dispatch, load_outbox  # noqa: PLC0415 - loaded at its step

        if load_outbox():
            kick_dispatch()
    except Exception as exc:  # noqa: BLE001 - never block startup on notifications
        log.warning("[FLUX] Notify queue skipped: %s", exc)
    # Discord bot: only for the projects whose token is on THIS PC.
    try:
        from features.notify.api import start_discord_bots  # noqa: PLC0415 - loaded at its step

        start_discord_bots()
    except Exception as exc:  # noqa: BLE001 - never block startup on the bot
        log.warning("[FLUX] Discord bot skipped: %s", exc)
    yield
    try:
        from features.notify.api import stop_discord_bots  # noqa: PLC0415 - loaded at its step

        stop_discord_bots()
    except Exception as exc:  # noqa: BLE001
        log.debug("[FLUX] Discord bot stop skipped: %s", exc)
    try:
        from flux_flows.services import scheduler as flows_scheduler  # noqa: PLC0415 - loaded at its step

        await flows_scheduler.stop()
    except Exception as exc:  # noqa: BLE001 - never block shutdown on the Flows scheduler
        log.debug("[FLUX] Flows scheduler stop skipped: %s", exc)
    # Best-effort: release ZBrush if a freeze is active, so a graceful shutdown never
    # leaves it frozen. Electron hard-kills the sidecar on quit (this may not run),
    # so the app-close release also fires from the Electron side before the kill.
    try:
        from dcc.zbrush.client import zbrush_client  # noqa: PLC0415 - loaded at its step

        zbrush_client.release(timeout=1.0)
    except Exception as exc:  # noqa: BLE001 - never block shutdown on a ZBrush hiccup
        log.debug("[FLUX] ZBrush release on shutdown skipped: %s", exc)
    log.info("[FLUX] Backend shutting down")


app = FastAPI(title="FLUX Backend", version=APP_VERSION, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",  # Vite dev server
        "null",  # Electron file:// — Chromium envoie Origin: null
    ],
    allow_methods=["*"],
    allow_headers=["*"],
    # ETag is not a CORS-safelisted response header, so the renderer (different
    # origin than 127.0.0.1:8765) cannot read it for conditional GETs unless it
    # is explicitly exposed. Required by the Phase 2 304 short-circuit.
    expose_headers=["ETag"],
)
# Added after CORS so it runs first: browser requests without the per-launch token
# are refused before reaching any route (security S1, see core/api_auth.py).
app.add_middleware(ApiAuthMiddleware)


# B3 (2026-09-28): measure before optimizing. Every request slower than
# FLUX_SLOW_REQUEST_MS (default 300) is logged with its duration.
_SLOW_MS = float(os.environ.get("FLUX_SLOW_REQUEST_MS", "300"))
_NO_PRODUCTION_IMPACT = ("/activity", "/logs", "/calendar")


@app.middleware("http")
async def log_slow_requests(request: Request, call_next: RequestResponseEndpoint) -> Response:
    start = time.perf_counter()
    response = await call_next(request)
    # Any local write may change what GET /production shows (folders, publishes,
    # production.json): drop the short-lived production cache once it is done.
    # Chat / read-state / logs / calendar writes never touch production data.
    writes = request.method not in ("GET", "HEAD", "OPTIONS")
    if writes and not request.url.path.startswith(_NO_PRODUCTION_IMPACT):
        invalidate_scan_cache()
    ms = (time.perf_counter() - start) * 1000
    if ms >= _SLOW_MS:
        # The ping of a closed software waits for its timeout: slow by nature, not a warning.
        level = logging.DEBUG if request.url.path.endswith("/ping") else logging.WARNING
        log.log(level, "[slow] %s %s %.0f ms", request.method, request.url.path, ms)
    return response


@app.exception_handler(PublishError)
async def publish_refused(request: Request, exc: PublishError) -> JSONResponse:
    """Every publish route answers a refusal, or a LIVE that stayed behind, with the text the artist reads."""
    log.warning("Publish not done on %s: %s", request.url.path, exc)
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    """Log any uncaught route error to the FLUX log and hand its message to the front.

    Without this a crash is a bare "HTTP 500" in the UI and the traceback only goes
    to uvicorn's stderr, which the packaged app (console=False) never shows.
    """
    log.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": f"Erreur interne ({type(exc).__name__}) : {exc}"},
    )


@app.get(api_auth.TOKEN_PATH, tags=["Health"])
async def api_token() -> dict[str, Any]:
    """Hand the per-launch API token to the Electron main process (non-browser only,
    enforced by ApiAuthMiddleware)."""
    return {"token": api_auth.API_TOKEN}


@app.get("/health", tags=["Health"])
async def health() -> dict[str, Any]:
    """Liveness probe. Dependency-free and instant, so the Electron shell (and the
    renderer's reconnect banner) can tell a truly-ready backend from a port that is
    merely bound but not serving yet. Returns as soon as the app can route.
    `bricks` is the load state of each router, computed once at import: no I/O."""
    return {"ok": True, "bricks": BRICK_STATES}


def mount_bricks(
    target: FastAPI, rows: Iterable[tuple[str, str, str, str]] = ROUTERS
) -> dict[str, dict[str, str | None]]:
    """Import and mount each router of the table, each in its own try/except.

    A router that fails to import (or has no `router`) is logged with its traceback and
    left out: the others still mount and the backend still starts. Returns
    {name: {"state": "up"|"down", "error": str|None}} in table order.
    """
    states: dict[str, dict[str, str | None]] = {}
    for name, module, prefix, tag in rows:
        try:
            mod = importlib.import_module(module)
            target.include_router(mod.router, prefix=prefix, tags=[tag])
        except Exception as exc:  # one broken brick never stops the backend
            log.error("[FLUX] Brick %s (%s) not loaded", name, module, exc_info=exc)
            states[name] = {"state": "down", "error": f"{type(exc).__name__}: {exc}"}
        else:
            states[name] = {"state": "up", "error": None}
    return states


BRICK_STATES = mount_bricks(app)


def serve() -> None:
    """Run the API, also from a windowed exe started by a double click, which has no stdout or stderr."""
    # uvicorn asks each stream if it is a terminal: a missing one gets a null stream, open as long as the process.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")


if __name__ == "__main__":
    serve()

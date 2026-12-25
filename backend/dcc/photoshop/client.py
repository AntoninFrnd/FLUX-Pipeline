# client.py — connection check + library bootstrap for Photoshop over COM (V6 B6).
#
# Photoshop is driven from outside via COM, so there is no socket/plugin: "connected"
# means Photoshop is running and COM answers. The photoshop-python-api library is
# lazy-imported so the backend runs without it (status = lib_missing). Because COM
# can auto-launch Photoshop, the status check attaches to an already-running
# instance (GetActiveObject) instead of Dispatch, so polling never starts Photoshop.

# ruff: noqa: ANN401  COM objects have no types

# Pyright: photoshop-python-api and comtypes are untyped.
# pyright: reportMissingTypeStubs=false, reportMissingModuleSource=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportCallIssue=false

from __future__ import annotations

import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager, suppress
from typing import Any

from flux_runtime.logs import get_logger

log = get_logger(__name__)

# The pip requirement, kept in one place so the install path and the user hint match.
_PIP_PACKAGE = "photoshop-python-api"

_COM_NAME = "Photoshop.Application"
# Photoshop 2020 is 130, 2027 is 210: ten more each year, the newest asked first.
_COM_VERSIONS = range(300, 120, -10)


# MK_E_UNAVAILABLE: no running Photoshop registered in COM, the normal state when it is
# closed. The status poll hits it every few seconds (2026-09-25: the log was flooded).
_MK_E_UNAVAILABLE = -2147221021
_last_attach_error: str | None = None


def _log_attach_failure(exc: Exception) -> None:
    """Log a COM attach failure once per distinct reason, never "Photoshop closed"."""
    global _last_attach_error
    msg = str(exc)
    if _MK_E_UNAVAILABLE in getattr(exc, "args", ()) or str(_MK_E_UNAVAILABLE) in msg:
        return
    if msg != _last_attach_error:
        _last_attach_error = msg
        log.debug("Photoshop COM attach failed: %s", msg)


def library_available() -> bool:
    """True when photoshop-python-api can be imported in the backend env."""
    try:
        import photoshop.api  # noqa: F401, PLC0415  import probe of the optional library  # pyright: ignore[reportUnusedImport]

        return True
    except Exception:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return False


@contextmanager
def com_apartment() -> Generator[None]:
    """Initialise COM for the current thread.

    FastAPI runs these calls in executor threads, where COM is not initialised:
    every COM call then fails and Photoshop reads as "not running".
    """
    try:
        import comtypes  # noqa: PLC0415  optional Windows library
    except Exception:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        yield
        return
    comtypes.CoInitialize()
    try:
        yield
    finally:
        comtypes.CoUninitialize()


def _active_photoshop() -> Any:
    """Attach to a running Photoshop (never launches it). Raises when not running.

    Each version has its own COM name and the plain one only means the last version registered: with several
    versions installed, they are all asked, the newest first.
    """
    import comtypes.client  # noqa: PLC0415  optional Windows library

    for version in _COM_VERSIONS:
        with suppress(OSError):
            return comtypes.client.GetActiveObject(f"{_COM_NAME}.{version}", dynamic=True)
    return comtypes.client.GetActiveObject(_COM_NAME, dynamic=True)


def status() -> dict[str, Any]:
    """Report Photoshop connectivity as an actionable state.

    Returns a dict with:
      reason: "ok" | "lib_missing" | "not_running"
      lib_installed: bool
      connected: bool
      version: str | None
      error: str | None
    """
    if not library_available():
        return {
            "reason": "lib_missing",
            "lib_installed": False,
            "connected": False,
            "version": None,
            "error": f"{_PIP_PACKAGE} indisponible dans l'env backend",
        }
    # Attach to a running Photoshop only (never launch it from a poll).
    try:
        with com_apartment():
            app = _active_photoshop()
            version = str(getattr(app, "version", ""))
            del app
        return {
            "reason": "ok",
            "lib_installed": True,
            "connected": True,
            "version": version,
            "error": None,
        }
    except ImportError as exc:
        return {
            "reason": "lib_missing",
            "lib_installed": True,
            "connected": False,
            "version": None,
            "error": f"comtypes indisponible: {exc}",
        }
    except Exception as exc:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        _log_attach_failure(exc)
        return {
            "reason": "not_running",
            "lib_installed": True,
            "connected": False,
            "version": None,
            "error": "Photoshop n'est pas lancé (ou COM ne répond pas)",
        }


def ping() -> dict[str, Any]:
    """Return {ok, version} when Photoshop is reachable over COM, else {ok: False}.

    Kept for the generic /{dcc}/ping route. Delegates to status()."""
    st = status()
    return {"ok": st["connected"], "version": st["version"], "error": st["error"]}


def open_document(abs_path: str) -> dict[str, Any]:
    """Open a file in Photoshop over COM (launches Photoshop if needed).

    Unlike status(), this uses Dispatch so it starts Photoshop when closed, which
    is what the artist wants from a "Ouvrir dans Photoshop" action.
    Returns {ok, error}.
    """
    if not library_available():
        return {"ok": False, "error": f"{_PIP_PACKAGE} indisponible dans l'env backend"}
    try:
        import photoshop.api as ps  # noqa: PLC0415  optional Windows library
    except Exception as exc:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return {"ok": False, "error": str(exc)}
    try:
        with com_apartment():
            app = ps.Application()
            app.open(abs_path)
            del app
        return {"ok": True, "error": None}
    except Exception as exc:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return {"ok": False, "error": str(exc)}


def ensure_library() -> dict[str, Any]:
    """Install photoshop-python-api into the backend env when missing.

    the maintainer's choice: auto-install. In a frozen exe pip has no target, so fall back to
    a clear hint instead of failing silently.
    Returns {ok, already, installed, frozen, message}.
    """
    if library_available():
        return {
            "ok": True,
            "already": True,
            "installed": False,
            "frozen": False,
            "message": f"{_PIP_PACKAGE} déjà installé",
        }

    # A PyInstaller-frozen backend has no pip to install into: guide instead.
    if getattr(sys, "frozen", False):
        return {
            "ok": False,
            "already": False,
            "installed": False,
            "frozen": True,
            "message": (f"Installe {_PIP_PACKAGE} dans l'env Python de FLUX : pip install {_PIP_PACKAGE}"),
        }

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", _PIP_PACKAGE],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except Exception as exc:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return {"ok": False, "already": False, "installed": False, "frozen": False, "message": f"pip a échoué: {exc}"}

    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        log.warning("photoshop lib install failed: %s", " | ".join(tail))
        return {
            "ok": False,
            "already": False,
            "installed": False,
            "frozen": False,
            "message": f"pip install {_PIP_PACKAGE} a échoué (voir logs)",
        }

    ok = library_available()
    return {
        "ok": ok,
        "already": False,
        "installed": ok,
        "frozen": False,
        "message": f"{_PIP_PACKAGE} installé" if ok else "Installé mais import toujours KO",
    }

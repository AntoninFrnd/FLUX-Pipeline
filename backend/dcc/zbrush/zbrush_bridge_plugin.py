r"""
FLUX ZBrush Bridge Plugin — v1.2
=================================
Place this file in ZBrush's ZPlugs64 directory.
ZBrush auto-executes every .py in that folder at startup.

ZBrush 2024+ (Maxon): %APPDATA%\Maxon\Maxon ZBrush YYYY_HASH\ZStartup\ZPlugs64\
Classic path        : %USERPROFILE%\Documents\ZBrushData\ZStartup\ZPlugs64\
macOS               : ~/Library/Application Support/ZBrush/ZStartup/ZPlugs64/

The plugin starts a TCP server on 127.0.0.1:9876 that accepts JSON commands
from the FLUX desktop app and executes them using the zbrush.commands API.

Protocol (newline-framed JSON):
  Request  : {"action": "export_obj", "path": "C:/out/mesh.obj", "options": {...}}\n
  Response : {"status": "ok"}\n  or  {"status": "error", "msg": "..."}\n

Flows verbs (P6b step 9, 2026-10-24, zbrush.commands per the Maxon SDK, TO VALIDATE LIVE).
Like every command, only served inside the freeze loop (the artist clicked Export FLUX):
  {"action": "open", "path": ".zpr"|".ztl", "discard"}      -> {"status": "ok", "project"}
  {"action": "save"} / {"action": "save_as", "path", "copy"} -> {"status": "ok", "project"}
  {"action": "import", "kind": "mesh"|"tool", "path"}        -> {"status": "ok"}
  {"action": "run", "code", "secret"}  -> {"ok": true, "result", "trace"} (machine secret,
  read from %APPDATA%/FluxPipeline/bridge_secret.txt: no sidecar file in ZPlugs64)
"""
# ZBrush's objects have no types.
# Imports beside the code they serve, prints for the software's console, host API names.
# ruff: noqa: ANN401, T201, N806
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false, reportMissingImports=false, reportMissingModuleSource=false, reportMissingTypeStubs=false, reportAttributeAccessIssue=false, reportOptionalMemberAccess=false, reportMissingTypeArgument=false, reportUnknownLambdaType=false, reportConstantRedefinition=false, reportPossiblyUnboundVariable=false, reportGeneralTypeIssues=false, reportUnusedVariable=false, reportArgumentType=false, reportCallIssue=false

from __future__ import annotations

import contextlib
import json
import os
import re
import select
import socket
import sys
import threading
import time
import traceback
from typing import Any

try:
    from zbrush import commands as zbc

    _ZBRUSH_AVAILABLE = True
    _ZBRUSH_IMPORT_ERR = None
except ImportError as _e:
    _ZBRUSH_AVAILABLE = False
    _ZBRUSH_IMPORT_ERR = repr(_e)

HOST = "127.0.0.1"
PORT = int(os.environ.get("FLUX_ZBRUSH_PORT", "9876"))

# ── Logging helper ────────────────────────────────────────────────────────────
# Writes to a file at %USERPROFILE%\flux_zbrush_bridge.log so the user can read
# the full output without relying on ZBrush's no-copy-paste Python console.

_LOG_FILE = os.path.join(os.path.expanduser("~"), "flux_zbrush_bridge.log")
_BG_LOG_FILE = os.path.join(os.path.expanduser("~"), "flux_zbrush_bridge_bg.log")
_MAIN_THREAD = threading.current_thread()

# Raw file descriptor opened on the main thread, reused for write() syscalls
# from the background thread. open()/close() seem to block in ZBrush's
# embedded Python from non-main threads (file-lock contention with the host).
# A single os.write() syscall is the same kind of operation as socket I/O —
# which we've verified does work from background threads briefly.
try:
    _BG_LOG_FD: int | None = os.open(
        _BG_LOG_FILE,
        os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
    )
except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
    _BG_LOG_FD = None


def _log(msg: str) -> None:
    is_main = threading.current_thread() is _MAIN_THREAD
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n"
    if not is_main:
        if _BG_LOG_FD is not None:
            with contextlib.suppress(Exception):
                os.write(_BG_LOG_FD, line.encode("utf-8"))
        return
    with contextlib.suppress(Exception):
        print(line.rstrip("\n"), flush=True)
    try:
        with open(_LOG_FILE, "a", encoding="utf-8") as _f:
            _f.write(line)
    except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        pass


# Keep the previous loads in the log (a double load or an earlier session holding the
# port must stay visible), only reset it once it grows past 256 KB.
try:
    if os.path.getsize(_LOG_FILE) > 256 * 1024:
        with open(_LOG_FILE, "w", encoding="utf-8") as _f:
            _f.write("")
except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
    pass

_log("=== PLUGIN FILE LOAD ===")
_log(f"__name__={__name__!r}  __file__={globals().get('__file__', '<not set>')!r}")
_log(f"_ZBRUSH_AVAILABLE={_ZBRUSH_AVAILABLE}  import_err={_ZBRUSH_IMPORT_ERR}")
_log(f"HOST={HOST}  PORT={PORT}")
_log(f"sys.executable={sys.executable!r}")
_log(f"sys.version={sys.version!r}")
_log(f"current thread={threading.current_thread().name}  pid={os.getpid()}")


# ── FBX plugin ────────────────────────────────────────────────────────────────
# FBX goes through ZBrush's own FBX ExportImport plugin. The native Tool:Export and
# Tool:Import wait for an options panel nobody answers. The plugin asks for the file in
# a Windows dialog instead: the bridge types the path there and confirms.

_FBX_PALETTE = "Zplugin:FBX ExportImport"
_FBX_SCOPES = {"all": "All", "selected": "Selected", "visible": "Visible"}
_FBX_SWITCHES = {"smooth_normals": "SNormals", "triangles": "Tris", "layers": "Layers"}

_DIALOG_CLASS = "#32770"
_DIALOG_POLL_MS = 300
_WM_SETTEXT = 0x000C
_WM_COMMAND = 0x0111
_OK_BUTTON = 1
_NO_BUTTON = 7


def _apply_fbx_options(options: dict[str, Any]) -> None:
    zbc.press(f"{_FBX_PALETTE}:{_FBX_SCOPES.get(str(options.get('scope')), 'All')}")
    for key, item in _FBX_SWITCHES.items():
        if key in options:
            zbc.set(f"{_FBX_PALETTE}:{item}", 1 if options[key] else 0)


def _press_with_path(button: str, path: str) -> None:
    """Press a button that asks questions in Windows dialogs, and answer them: *path* where a
    file is asked, no to "save changes?" (FLUX asked the artist before).

    press() only returns once the dialogs are closed, so a timer of the same thread answers."""
    if sys.platform != "win32":
        raise RuntimeError("cette action de ZBrush passe par FLUX sous Windows seulement")
    import ctypes  # noqa: PLC0415  Windows only
    from ctypes import wintypes  # noqa: PLC0415  Windows only

    user32 = ctypes.WinDLL("user32")
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
    window_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    timer_callback = ctypes.WINFUNCTYPE(None, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, wintypes.DWORD)
    thread_id = ctypes.WinDLL("kernel32").GetCurrentThreadId()
    answered: set[int] = set()

    def visible(windows: list[int], class_name: str) -> list[int]:
        kept: list[int] = []
        name = ctypes.create_unicode_buffer(64)
        for window in windows:
            user32.GetClassNameW(wintypes.HWND(window), name, 64)
            if name.value == class_name and user32.IsWindowVisible(wintypes.HWND(window)):
                kept.append(window)
        return kept

    def listed(enumerate_windows: Any, parent: Any) -> list[int]:
        windows: list[int] = []

        def add(window: int, _param: int) -> bool:
            windows.append(window)
            return True

        enumerate_windows(parent, window_callback(add), 0)
        return windows

    def answer(*_timer: Any) -> None:
        for dialog in visible(listed(user32.EnumThreadWindows, thread_id), _DIALOG_CLASS):
            if dialog in answered:
                continue
            fields = visible(listed(user32.EnumChildWindows, wintypes.HWND(dialog)), "Edit")
            if fields:
                answered.add(dialog)
                user32.SendMessageW(fields[0], _WM_SETTEXT, 0, os.path.normpath(path))
                user32.PostMessageW(dialog, _WM_COMMAND, _OK_BUTTON, 0)
            elif user32.GetDlgItem(wintypes.HWND(dialog), _NO_BUTTON):
                answered.add(dialog)
                user32.PostMessageW(dialog, _WM_COMMAND, _NO_BUTTON, 0)

    on_timer = timer_callback(answer)
    timer = user32.SetTimer(None, 0, _DIALOG_POLL_MS, on_timer)
    try:
        zbc.press(button)
    finally:
        user32.KillTimer(None, timer)


# ── Command dispatcher ────────────────────────────────────────────────────────


# The verbs run inside the freeze loop, already on ZBrush's main thread.
def _on_main_thread(fn: Any, timeout: float = 600.0) -> dict[str, Any]:
    return fn()


_diag = _log


# ── Flows verbs (P6b step 9) ─────────────────────────────────────────────────


def _secret() -> str:
    """The machine secret: <script>.json written next to this script at install, else
    %APPDATA%/FluxPipeline/bridge_secret.txt (a bridge started by exec() has no __file__)."""
    try:
        with open(os.path.splitext(os.path.abspath(__file__))[0] + ".json", encoding="utf-8") as fh:
            value = str(json.load(fh).get("secret") or "")
            if value:
                return value
    except (OSError, ValueError, NameError):
        pass
    appdata = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    try:
        with open(os.path.join(appdata, "FluxPipeline", "bridge_secret.txt"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _run_code(cmd: dict[str, Any], namespace: dict[str, Any], soft: str) -> dict[str, Any]:
    """`run`: free Python in the soft, refused without the machine secret."""
    import hmac  # noqa: PLC0415  loaded on use
    import traceback  # noqa: PLC0415  loaded on use

    expected = _secret()
    if not expected or not hmac.compare_digest(str(cmd.get("secret") or ""), expected):
        return {
            "ok": False,
            "status": "error",
            "error": f"secret du bridge refuse : reinstalle le bridge {soft} depuis FLUX",
        }
    code = str(cmd.get("code") or "")

    def job() -> dict[str, Any]:
        ns = dict(namespace, __name__="__flux_flow__")
        try:
            exec(compile(code, "<flux flow>", "exec"), ns)
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            return {"ok": False, "status": "error", "error": str(exc), "trace": traceback.format_exc()}
        result = ns.get("result")
        try:
            json.dumps(result)
        except (TypeError, ValueError):
            result = repr(result)
        return {"ok": True, "status": "ok", "result": result, "trace": ""}

    return _on_main_thread(job, timeout=float(cmd.get("timeout") or 600.0))


def _verb(fn: Any, timeout: float = 600.0) -> dict[str, Any]:
    """fn() on the main thread, errors as {"status": "error"}."""

    def job() -> Any:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            _diag(f"verb failed: {exc!r}")
            return {"status": "error", "msg": str(exc)}

    return _on_main_thread(job, timeout=timeout)


def _zb_press_file(button: str, path: str) -> None:
    zbc.set_next_filename(path)
    zbc.press(button)


def _do_open(cmd: dict[str, Any]) -> dict[str, Any]:
    """.zpr = the whole project (File:Open, replaces the scene); .ztl = a tool added (Tool:Load Tool).
    ZBrush does not tell whether the project is modified: a .zpr needs discard_changes."""
    global _last_project
    path, discard = str(cmd.get("path") or ""), bool(cmd.get("discard"))
    low = path.lower()
    if not low.endswith((".zpr", ".ztl")):
        return {"status": "error", "msg": "open : un .zpr (projet) ou un .ztl (tool) attendu"}
    if not os.path.isfile(path):
        return {"status": "error", "msg": f"fichier introuvable : {path}"}
    if low.endswith(".zpr") and not discard:
        return {
            "status": "error",
            "msg": "ZBrush ne dit pas si le projet est modifie : coche discard_changes "
            "pour ouvrir un .zpr (le travail non enregistre est perdu)",
        }

    def fn() -> dict[str, Any]:
        global _last_project
        if low.endswith(".zpr"):
            zbc.set_next_filename(path)
            _press_with_path("File:Open", path)
            _last_project = path.replace("\\", "/")
        else:
            _zb_press_file("Tool:Load Tool", path)
        return {"status": "ok", "project": path}

    return _verb(fn)


def _do_save(cmd: dict[str, Any]) -> dict[str, Any]:
    def fn() -> dict[str, Any]:
        last = _remember_project()
        if not last.lower().endswith(".zpr"):
            return {"status": "error", "msg": "projet jamais enregistre : utilise zbSaveAs"}
        _zb_press_file("File:Save As", last)
        return {"status": "ok", "project": last}

    return _verb(fn)


def _do_save_as(cmd: dict[str, Any]) -> dict[str, Any]:
    """.zpr = the project (File:Save As, becomes the current project); .ztl = the active tool,
    always a copy (its path is restored, the artist's next save goes to their own file)."""
    path, copy = str(cmd.get("path") or ""), bool(cmd.get("copy"))
    low = path.lower()
    if not low.endswith((".zpr", ".ztl")):
        return {"status": "error", "msg": "save_as : un .zpr (projet) ou un .ztl (tool) attendu"}
    if low.endswith(".zpr") and copy:
        return {"status": "error", "msg": "save_as : copie d'un .zpr non geree par ZBrush (decoche copy)"}

    def fn() -> Any:
        global _last_project
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        if low.endswith(".zpr"):
            _zb_press_file("File:Save As", path)
            _last_project = path.replace("\\", "/")
        else:
            _save_tool_to(path)
        resp = _written(path, "ZPR" if low.endswith(".zpr") else "ZTL", wait=15.0)
        if resp.get("status") == "ok":
            resp["project"] = path
        return resp

    return _verb(fn)


def _do_import(cmd: dict[str, Any]) -> dict[str, Any]:
    """mesh = into the active tool (Tool:Import, obj / fbx...); tool = a .ztl loaded as a new tool."""
    kind, path = str(cmd.get("kind") or "mesh"), str(cmd.get("path") or "")
    if not os.path.isfile(path):
        return {"status": "error", "msg": f"fichier introuvable : {path}"}
    if kind not in ("mesh", "tool"):
        return {"status": "error", "msg": f"import : kind inconnu {kind} (mesh, tool)"}

    def fn() -> dict[str, Any]:
        if path.lower().endswith(".fbx"):
            _press_with_path(f"{_FBX_PALETTE}:Import", path)
        else:
            _zb_press_file("Tool:Import" if kind == "mesh" else "Tool:Load Tool", path)
        return {"status": "ok"}

    return _verb(fn)


_VERBS = {
    "open": _do_open,
    "save": _do_save,
    "save_as": _do_save_as,
    "import": _do_import,
    "run": lambda cmd: _run_code(cmd, {"zbc": zbc}, "ZBrush"),
}


def _dispatch(cmd: dict[str, Any]) -> dict[str, Any]:
    action = cmd.get("action", "")

    if action == "ping":
        # No zbc.* call — ping must NEVER block on ZBrush's main thread.
        # _dispatch only runs inside the freeze loop: the user clicked Export FLUX,
        # "publishing" tells FLUX to open its Publisher page.
        return {"status": "ok", "version": "ZBrush 2026", "publishing": True}

    if not _ZBRUSH_AVAILABLE:
        return {"status": "error", "msg": "zbrush module not available"}

    if action in _VERBS:
        return _VERBS[action](cmd)

    elif action == "get_mesh_info":
        try:
            points = int(zbc.query_mesh3d(0)[0])
            polys = int(zbc.query_mesh3d(1)[0])
            tool = zbc.get_active_tool_path()
            return {"status": "ok", "data": {"points": points, "polys": polys, "tool": tool}}
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            return {"status": "error", "msg": str(exc)}

    elif action == "export_ztl":
        path = cmd.get("path", "")
        if not path:
            return {"status": "error", "msg": "Missing path"}
        try:
            _save_tool_to(path)
            return _written(path, "ZTL")
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            return {"status": "error", "msg": str(exc)}

    elif action == "export_obj":
        path = cmd.get("path", "")
        if not path:
            return {"status": "error", "msg": "Missing path"}
        try:
            _zb_press_file("Tool:Export", path)
            return _written(path, "OBJ")
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            return {"status": "error", "msg": str(exc)}

    elif action == "export_fbx":
        path = cmd.get("path", "")
        options = cmd.get("options", {})
        if not path:
            return {"status": "error", "msg": "Missing path"}
        try:
            _apply_fbx_options(options)
            _press_with_path(f"{_FBX_PALETTE}:Export", path)
            return _written(path, "FBX", wait=15.0)
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            return {"status": "error", "msg": str(exc)}

    return {"status": "error", "msg": f"Unknown action: {action}"}


def _written(path: str, label: str, wait: float = 3.0) -> dict[str, Any]:
    """ok only if ZBrush really wrote the file (a press can silently do nothing).
    Waits a little: some exporters finish writing just after press() returns."""
    deadline = time.time() + wait
    while True:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return {"status": "ok", "path": path}
        if time.time() >= deadline:
            return {"status": "error", "msg": f"ZBrush n'a pas ecrit le fichier {label} : {path}"}
        time.sleep(0.2)


def _save_tool_to(path: str) -> None:
    """Save the active tool as .ztl at *path*. Tool:Save would overwrite the artist's own
    file or stop on a message, only Tool:Save As takes a new path. The tool then gets its
    own path back, so the artist's next save still goes to their file."""
    tool = zbc.get_active_tool_index()
    artist_path = zbc.get_tool_path(tool)
    try:
        _zb_press_file("Tool:Save As", path)
    finally:
        try:
            zbc.set_tool_path(tool, artist_path)
            zbc.update(redraw_ui=True)
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            _log(f"Restoring tool path {artist_path!r} failed: {exc!r}")


# ── Server socket singleton ───────────────────────────────────────────────────
# Bound once on the main thread at plugin init. Reused across ZBrush sessions
# without rebinding (prevents WSAEADDRINUSE / CLOSE_WAIT accumulation).

_server_sock: socket.socket | None = None
# Safety deadline for the freeze loop: ZBrush never stays frozen past this even if
# every stop/release fails. Kept short (3 min) so a stuck publish self-releases.
FREEZE_TIMEOUT = int(os.environ.get("FLUX_ZBRUSH_TIMEOUT", "180"))  # 3 min default


def _init_server_socket(attempts: int = 1, delay: float = 0.5) -> bool:
    """Bind and listen on the main thread. Reuse existing socket if alive.

    Retries *attempts* times: at ZBrush startup the port can still be held for a
    moment by a previous ZBrush that is closing (WSAEADDRINUSE 10048)."""
    global _server_sock
    existing: socket.socket | None = getattr(sys, "_flux_zbrush_sock", None)
    if existing is not None:
        try:
            existing.fileno()  # raises OSError if socket is closed
            _server_sock = existing
            _log(f"Reusing existing socket fileno={existing.fileno()}")
            return True
        except OSError:
            _log("Existing socket dead — recreating")
    for attempt in range(1, attempts + 1):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind((HOST, PORT))
            sock.listen(32)
            sock.setblocking(False)  # required for select.select(timeout=0)
            sys._flux_zbrush_sock = sock
            _server_sock = sock
            _log(f"Socket bound and listening on {HOST}:{PORT}")
            return True
        except OSError as exc:
            sock.close()
            _log(f"Bind failed (attempt {attempt}/{attempts}): {exc!r}")
            if attempt < attempts:
                time.sleep(delay)
    return False


def _start_bg_responder() -> None:
    """Start the idle ping responder once (survives plugin reload via the sys guard)."""
    try:
        if not getattr(sys, "_flux_zbrush_bg_started", False):
            threading.Thread(target=_bg_accept_loop, daemon=True, name="flux-zbrush-ping").start()
            sys._flux_zbrush_bg_started = True
            _log("Background ping responder thread started")
    except Exception as _te:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _log(f"BG ping thread start failed (non-critical): {_te!r}")


# ── Connection handler ────────────────────────────────────────────────────────


def _recv_and_dispatch(conn: socket.socket) -> bool:
    """Read one JSON command, dispatch it, send response.

    Returns True if the action was 'stop' (caller should break the freeze loop).
    The connection is closed gracefully (FIN): an abortive close (SO_LINGER 0, RST)
    lets Windows drop the answer before FLUX reads it, and FLUX then gets
    WinError 10054 although the export itself succeeded.
    """
    conn.settimeout(3.0)
    buf = b""
    stop = False
    action = ""
    try:
        while b"\n" not in buf:
            chunk = conn.recv(4096)
            if not chunk:
                return False  # probe-only connection (connected then immediately closed)
            buf += chunk
        cmd = json.loads(buf.split(b"\n")[0].decode("utf-8"))
        action = cmd.get("action", "")
        if action in ("stop", "cancel"):
            resp = {"status": "ok"}
            stop = True
        else:
            if action != "ping":
                _log(f"Command {action!r} received")
            resp = _dispatch(cmd)
            if action != "ping":
                _log(f"Command {action!r} -> {resp!r}")
        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        with contextlib.suppress(OSError):
            conn.sendall((json.dumps({"status": "error", "msg": str(exc)}) + "\n").encode("utf-8"))
    except OSError as exc:
        _log(f"Connection error on {action or 'command'}: {exc!r}")
    finally:
        _close_gracefully(conn)
    return stop


def _close_gracefully(conn: socket.socket) -> None:
    """Send FIN and close, so the answer already sent always reaches the client."""
    with contextlib.suppress(OSError):
        conn.shutdown(socket.SHUT_WR)
    with contextlib.suppress(OSError):
        conn.close()


# ── Background ping responder (served OUTSIDE the freeze loop) ─────────────────
# The freeze loop owns the socket only during a publish, so outside a publish the
# OS accepts the TCP connection but nobody reads it and a ping just times out —
# which left FLUX showing "not connected" until the user clicked Publish. This
# daemon accepts + answers pings while idle so FLUX can detect ZBrush any time.
# It only ever does socket I/O + a static ping reply: NO zbc.* call runs off the
# main thread. It yields to the freeze loop via the _in_freeze guard.


def _serve_idle(conn: socket.socket) -> None:
    """Answer one request while idle. Only ping (and a stop/cancel ack) are safe;
    a real export received while idle is refused so the client fails fast."""
    conn.settimeout(2.0)
    buf = b""
    try:
        while b"\n" not in buf:
            chunk = conn.recv(4096)
            if not chunk:
                return
            buf += chunk
        action = json.loads(buf.split(b"\n")[0].decode("utf-8")).get("action", "")
        if action == "ping":
            resp = {"status": "ok", "version": "ZBrush 2026"}
        elif action in ("stop", "cancel"):
            resp = {"status": "ok"}  # nothing to release when idle — ack anyway
        else:
            resp = {"status": "error", "msg": "ZBrush idle: click Publish to FLUX first"}
        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
    except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        pass
    finally:
        _close_gracefully(conn)


def _bg_accept_loop() -> None:
    """Daemon thread: accept + answer pings while ZBrush is NOT publishing."""
    if _server_sock is None:
        return
    _log("Background ping responder loop started")
    while True:
        try:
            if _in_freeze:
                time.sleep(0.1)
                continue
            ready, _, _ = select.select([_server_sock], [], [], 0.2)
            if ready and not _in_freeze:
                conn, _addr = _server_sock.accept()
                _serve_idle(conn)
        except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            time.sleep(0.2)


# ── Freeze loop (T3) ──────────────────────────────────────────────────────────


def _listen_loop() -> None:
    """Runs on ZBrush main thread inside zbc.freeze().

    Uses select.select(timeout=0) — non-blocking poll — so ZBrush's event loop
    stays responsive between iterations. Exits on 'stop' command or global timeout.
    """
    _log("Freeze loop started")
    deadline = time.time() + FREEZE_TIMEOUT
    while time.time() < deadline:
        try:
            ready, _, _ = select.select([_server_sock], [], [], 0)
            if ready:
                conn, addr = _server_sock.accept()
                _log(f"Connection from {addr}")
                if _recv_and_dispatch(conn):
                    _log("Stop received — exiting freeze loop")
                    break
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            _log(f"Freeze loop error: {exc!r}")
            _log(traceback.format_exc())
        time.sleep(0.05)
    _log("Freeze loop exited")


# ── ZBrush UI (T2) ───────────────────────────────────────────────────────────

_in_freeze = False


def _focus_flux_window() -> None:
    """Bring the FLUX Electron window to the foreground (Windows only).

    Matches windows with "FLUX" in the title, then filters by process name so that
    VSCode (which shows the repo folder "Flux_Pipeline_dev" in its title) is excluded.
    Prefers windows owned by electron.exe or any process name containing "flux".
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes  # noqa: PLC0415  loaded on use
        import ctypes.wintypes as _wt  # noqa: PLC0415  loaded on use

        _u32 = ctypes.windll.user32
        _k32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

        candidates: list[tuple[int, int, str, str]] = []  # (score, hwnd, title, proc_path)

        @ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
        def _enum(hwnd: int, _: int) -> bool:
            if not _u32.IsWindowVisible(hwnd):
                return True
            title_buf = ctypes.create_unicode_buffer(512)
            _u32.GetWindowTextW(hwnd, title_buf, 512)
            title = title_buf.value
            if not title or "FLUX" not in title.upper():
                return True
            # Get owner process path to distinguish Electron from Code.exe
            pid = _wt.DWORD(0)
            _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc_path = ""
            hproc = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if hproc:
                pbuf = ctypes.create_unicode_buffer(1024)
                psize = _wt.DWORD(1024)
                _k32.QueryFullProcessImageNameW(hproc, 0, pbuf, ctypes.byref(psize))
                _k32.CloseHandle(hproc)
                proc_path = pbuf.value
            proc_upper = proc_path.upper()
            # Skip known non-targets (editors whose titles show the repo folder name)
            if any(x in proc_upper for x in ("CODE.EXE", "DEVENV.EXE", "RIDER64.EXE")):
                return True
            score = 10 if ("ELECTRON" in proc_upper or "FLUX" in proc_upper) else 0
            candidates.append((score, hwnd, title, proc_path))
            return True

        _u32.EnumWindows(_enum, 0)
        if candidates:
            candidates.sort(reverse=True)
            _, hwnd, title, proc_path = candidates[0]
            _u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            _u32.SetForegroundWindow(hwnd)
            _log(f"FLUX window focused hwnd={hwnd} title={title!r} proc={proc_path!r}")
        else:
            _log("FLUX window not found — is FLUX running?")
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _log(f"_focus_flux_window error: {exc!r}")


def _focus_zbrush_window() -> None:
    """Bring ZBrush's own main window to the foreground (Windows only).
    Runs inside ZBrush's process so we locate the window by matching our own PID."""
    if sys.platform != "win32":
        return
    try:
        import ctypes  # noqa: PLC0415  loaded on use
        import ctypes.wintypes as _wt  # noqa: PLC0415  loaded on use

        _u32 = ctypes.windll.user32

        cur_pid = os.getpid()
        found: list[int] = []  # [hwnd] — mutable container avoids nonlocal in callback

        @ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
        def _enum(hwnd: int, _: int) -> bool:
            if not _u32.IsWindowVisible(hwnd):
                return True
            pid = _wt.DWORD(0)
            _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != cur_pid:
                return True
            buf = ctypes.create_unicode_buffer(512)
            _u32.GetWindowTextW(hwnd, buf, 512)
            if buf.value:
                found.append(hwnd)
            return True

        _u32.EnumWindows(_enum, 0)
        if found:
            hwnd = found[0]
            _u32.ShowWindow(hwnd, 9)  # SW_RESTORE
            _u32.SetForegroundWindow(hwnd)
            _log(f"ZBrush window refocused hwnd={hwnd}")
        else:
            _log("ZBrush main window not found")
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _log(f"_focus_zbrush_window error: {exc!r}")


def _on_publish_click(*args: object, **kwargs: object) -> None:
    """Callback for the 'Publish to FLUX' button in ZPlugin:FLUX.
    *args/**kwargs accepted — ZBrush may pass positional arguments to button callbacks."""
    global _in_freeze
    # Direct write bypasses _log() threading guard — confirms callback fires
    try:
        with open(_LOG_FILE, "a", encoding="utf-8") as _f:
            _f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] _on_publish_click ENTERED args={args!r}\n")
    except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        pass
    if _in_freeze:
        if _ZBRUSH_AVAILABLE:
            zbc.show_note("Publication en cours, FLUX est en train de publier.")
        return
    if _server_sock is None:
        # The port was busy at startup: try again now that the old holder may be gone.
        if _init_server_socket(attempts=3):
            _start_bg_responder()
        else:
            if _ZBRUSH_AVAILABLE:
                zbc.show_note(
                    f"Bridge FLUX indisponible : le port {PORT} est pris par un autre programme.\n"
                    "Ferme les autres ZBrush puis reclique."
                )
            return
    _autosave_ztl()  # option 2: a .ztl at each FLUX click, before the publish
    _in_freeze = True
    _focus_flux_window()
    _log("Entering zbc.freeze()")
    try:
        zbc.freeze(_listen_loop)
    finally:
        _in_freeze = False
        _log("zbc.freeze() returned — ZBrush UI restored")
        _focus_zbrush_window()


_VERSION_RE = re.compile(r"^(?P<stem>.*?)(?P<num>\d+)(?P<ext>\.zpr)$", re.IGNORECASE)


def next_increment_path(path: str) -> str:
    """Next version of a project path: 'Dragon_v004.zpr' -> 'Dragon_v005.zpr' (padding
    kept), 'Dragon.zpr' -> 'Dragon_v001.zpr'. Pure function, testable outside ZBrush."""
    base, ext = os.path.splitext(path)
    if ext.lower() != ".zpr":
        path, ext = base + ".zpr", ".zpr"
    m = _VERSION_RE.match(path)
    if not m:
        return f"{os.path.splitext(path)[0]}_v001.zpr"
    num = m.group("num")
    return f"{m.group('stem')}{int(num) + 1:0{len(num)}d}{m.group('ext')}"


# Last project (.zpr) saved or opened: the tool auto-save writes a .ztl would otherwise
# become ZBrush's "last used file" and Save +1 would version the auto-save instead.
_last_project: str = ""
_AUTOSAVE_FALLBACK_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "FLUX", "zbrush_autosave")


def autosave_ztl_path(project: str, tool: str, fallback_dir: str = _AUTOSAVE_FALLBACK_DIR) -> str:
    """Where the tool auto-save goes: next to the project (<project>_autosave.ztl), else
    <fallback_dir>/<tool>_autosave.ztl. One rolling file, overwritten each time.
    Pure function, testable outside ZBrush."""
    if project and project.lower().endswith(".zpr") and os.path.isdir(os.path.dirname(project)):
        return os.path.splitext(project)[0] + "_autosave.ztl"
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(tool or "tool")).strip("_.") or "tool"
    return os.path.join(fallback_dir, f"{name}_autosave.ztl").replace("\\", "/")


def _remember_project() -> str:
    """Refresh _last_project from ZBrush's last used file when it is a project."""
    global _last_project
    try:
        last = (zbc.get_last_used_filename() or "").replace("\\", "/")
        if last.lower().endswith(".zpr"):
            _last_project = last
    except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        pass
    return _last_project


def _autosave_ztl() -> None:
    """Option 2 (2026-09-30): save the active tool as .ztl at each FLUX button click,
    on top of ZBrush's native QuickSave (.zpr). Never blocks the button's own action."""
    if not _ZBRUSH_AVAILABLE:
        return
    try:
        target = autosave_ztl_path(_remember_project(), zbc.get_active_tool_path())
        os.makedirs(os.path.dirname(target), exist_ok=True)
        _save_tool_to(target)
        _log(f"Auto-save ztl -> {target} (written={os.path.isfile(target)})")
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _log(f"Auto-save ztl failed (non-critical): {exc!r}")


def _on_save_increment_click(*args: object, **kwargs: object) -> None:
    """'Save +1' button: saves the project as the next version next to the last one.
    No project saved yet (or the last file was an export): ZBrush asks for a name."""
    global _last_project
    if not _ZBRUSH_AVAILABLE:
        return
    try:
        last = _remember_project()
        if last.lower().endswith(".zpr") and os.path.isdir(os.path.dirname(last)):
            target = next_increment_path(last)
            while os.path.exists(target):  # never overwrite an existing version
                target = next_increment_path(target)
        else:
            target = zbc.ask_filename("*.zpr", "", "Sauvegarder le projet")
            if not target:
                return
        zbc.set_next_filename(target)
        zbc.press("File:Save As")
        _last_project = target.replace("\\", "/")
        zbc.set_notebar_text(f"FLUX : sauvegarde {os.path.basename(target)}")
        _log(f"Save +1 -> {target}")
        _autosave_ztl()
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _log(f"Save +1 failed: {exc!r}")
        zbc.show_note(f"Sauvegarde impossible : {exc}")


# Native ZBrush QuickSave (no timer exists in the Python API, so FLUX cannot drive an
# auto-save itself): the interval is set at startup. Item paths differ between builds.
AUTOSAVE_MINUTES = float(os.environ.get("FLUX_ZBRUSH_AUTOSAVE_MIN", "10"))
_QUICKSAVE_INTERVAL_PATHS = (
    "Preferences:QuickSave:Save Interval",
    "Preferences:Quick Save:Save Interval",
    "Preferences:QuickSave:Interval",
)


def _apply_autosave_interval() -> None:
    if not _ZBRUSH_AVAILABLE or AUTOSAVE_MINUTES <= 0:
        return
    for item in _QUICKSAVE_INTERVAL_PATHS:
        try:
            if zbc.exists(item):
                zbc.set(item, AUTOSAVE_MINUTES)
                _log(f"QuickSave interval {AUTOSAVE_MINUTES} min via {item}")
                return
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            _log(f"QuickSave interval via {item} failed: {exc!r}")
    _log("QuickSave interval item not found (non-critical)")


def _register_zbrush_ui() -> None:
    """Register the FLUX buttons in ZPlugin:FLUX Bridge (2026.1+ API). the maintainer can drag them
    into a custom UI (Preferences > Config > Enable Customize, Ctrl+Alt drag)."""
    if not _ZBRUSH_AVAILABLE:
        _log("ZBrush module not available — skipping UI registration")
        return
    try:
        ok1 = zbc.add_subpalette("ZPlugin:FLUX Bridge", title_mode=0)
        _log(f"add_subpalette → {ok1}")
        ok2 = zbc.add_button(
            "ZPlugin:FLUX Bridge:Publish to FLUX",
            "Publier le tool actif via FLUX Pipeline",
            _on_publish_click,
        )
        _log(f"add_button → {ok2}")
        ok3 = zbc.add_button(
            "ZPlugin:FLUX Bridge:Save +1",
            "Sauvegarde le projet en version suivante (v004 -> v005)",
            _on_save_increment_click,
        )
        _log(f"add_button Save +1 → {ok3}")
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _log(f"UI registration failed (non-critical): {exc!r}")
    # Top-level FLUX menu (2026-09-30): appended to the menu bar (after Help) and
    # docked in the right tray with an always-open sub-palette, so the two buttons are
    # always visible whatever UI is loaded. The API cannot put a bare button in the
    # menu bar itself.
    try:
        if zbc.add_palette("FLUX", docking_bar=1):
            zbc.add_subpalette("FLUX:Bridge", title_mode=2)
            zbc.add_button("FLUX:Bridge:Export FLUX", "Publier le tool actif via FLUX", _on_publish_click, width=1.0)
            zbc.add_button(
                "FLUX:Bridge:Save +1",
                "Sauvegarde le projet en version suivante (v004 -> v005)",
                _on_save_increment_click,
                width=1.0,
            )
            _log("FLUX palette registered (menu bar + right tray)")
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _log(f"FLUX palette registration failed (non-critical): {exc!r}")
    _apply_autosave_interval()


# ── Module-level init ─────────────────────────────────────────────────────────
# This block runs once at plugin load (ZBrush main thread).
# Singleton guards prevent double-bind if the plugin is reloaded.

try:
    # The buttons are always registered: if the port is busy now, the first click
    # retries the bind instead of leaving ZBrush without any FLUX menu.
    _bound = _init_server_socket(attempts=4)
    _register_zbrush_ui()
    if _bound:
        _start_bg_responder()
        _log("=== PLUGIN INIT COMPLETE ===")
    else:
        _log("=== SOCKET INIT FAILED — buttons registered, bind retried on click ===")
except Exception as _e:
    _log(f"!!! PLUGIN INIT FAILED: {_e!r}")
    _log(traceback.format_exc())
    raise

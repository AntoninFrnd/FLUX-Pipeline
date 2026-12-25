"""
FLUX Substance Painter bridge plugin (V6 B2, SKELETON — finish/verify live).

Placed in Painter's python/startup dir (installed by autostart.py): Painter starts
every startup module and calls start_plugin() at launch (a python/plugins module only
runs once ticked in the Python menu, the cause of "bridge ne repond pas"). This starts a small local
TCP server (newline-JSON) so the FLUX backend can ping Painter and trigger an
export via the substance_painter API.

Protocol:
  {"action": "ping"}                       -> {"status": "ok", "version": "..."}
  {"action": "export", "config": {...}}    -> {"status": "ok", "files": [...]}
  Flows verbs (P6b step 9, 2026-10-24, API per Adobe docs, TO VALIDATE LIVE):
  {"action": "open", "path"|"mesh", "discard"}       -> {"status": "ok", "project": path}
  {"action": "save"}                                 -> {"status": "ok", "project": path}
  {"action": "save_as", "path", "copy"}              -> {"status": "ok", "project": path}
  {"action": "import", "kind": "mesh", "path"}       -> {"status": "ok"}  (reload_mesh)
  {"action": "import", "kind": "resource", "path", "usage"} -> {"status": "ok", "url": ...}
  {"action": "run", "code", "secret"}                -> {"ok": true, "result": ..., "trace": ""}
  `run` requires the machine secret written next to this script (<script>.json) at install.

NOTE: export_project_textures' result shape is version-specific; the flattening
below is defensive and must be verified against the installed Painter version.
"""
# Painter's objects have no types.
# Imports beside the code they serve, prints for the software's console, host API names.
# ruff: noqa: ANN401, E402, T201, N806
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false, reportMissingImports=false, reportMissingModuleSource=false, reportMissingTypeStubs=false, reportAttributeAccessIssue=false, reportOptionalMemberAccess=false, reportMissingTypeArgument=false, reportUnknownLambdaType=false, reportConstantRedefinition=false, reportPossiblyUnboundVariable=false, reportGeneralTypeIssues=false, reportUnusedVariable=false, reportArgumentType=false, reportCallIssue=false

from __future__ import annotations

import json
import os
import socket
import threading
from typing import Any

try:
    import substance_painter as _sp
    import substance_painter.export as _sp_export

    _SP_AVAILABLE = True
except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
    _sp_export = None
    _sp = None
    _SP_AVAILABLE = False

HOST = "127.0.0.1"
# Base of Painter's assigned range (DCC_PORT_RANGES["SubstanceP"]); env override
# for multi-instance. Must match the backend client / status scan port.
PORT = int(os.environ.get("FLUX_SUBSTANCE_PORT", "7030"))
_LOAD_TIMEOUT_S = 600.0

_server_sock: socket.socket | None = None


# ── main-thread execution + diagnostic log (2026-09-24) ──────────────────────
# The DCC API is not thread-safe: socket threads hand the work to the Qt main
# thread through a queue polled by a QTimer (created at startup, on the main
# thread). Without Qt the work runs inline. Every step is appended to
# %TEMP%/flux_painter_bridge.log so "bridge ne repond pas" can be diagnosed without the DCC console.
import contextlib
import queue as _queue
import tempfile as _tempfile
import time as _time

_LOG_PATH = os.path.join(_tempfile.gettempdir(), "flux_painter_bridge.log")
_jobs: _queue.Queue = _queue.Queue()
_timer = None


def _diag(msg: str) -> None:
    try:
        with open(_LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(_time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass
    print("[FLUX] " + msg)


_draining = False


def _drain() -> None:
    # The app pumps Qt events while it exports, so this timer fires again in the
    # middle of a job: never start another API call inside one (Mari crashed that
    # way, 2026-09-26). A job whose caller gave up waiting is skipped.
    global _draining
    if _draining:
        return
    _draining = True
    try:
        while True:
            try:
                fn, box, done = _jobs.get_nowait()
            except _queue.Empty:
                return
            if box.get("abandoned"):
                done.set()
                continue
            name = getattr(fn, "__name__", "job")
            _diag(f"main thread: {name} start")
            try:
                box["result"] = fn()
            except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
                box["result"] = {"status": "error", "msg": str(exc)}
            _diag(f"main thread: {name} done")
            done.set()
    finally:
        _draining = False


def _start_main_thread_pump() -> None:
    global _timer
    if _timer is not None:
        return
    QtCore = None
    for mod in ("PySide6", "PySide2"):
        try:
            QtCore = __import__(mod + ".QtCore", fromlist=["QtCore"])
            break
        except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            continue
    if QtCore is None:
        _diag("Qt not found: DCC calls run in the socket thread")
        return
    _timer = QtCore.QTimer()
    _timer.timeout.connect(_drain)
    _timer.start(50)


def _on_main_thread(fn: Any, timeout: float = 600.0) -> dict[str, Any]:
    """Run fn() on the DCC main thread and return its result."""
    if _timer is None:
        return fn()
    box: dict[str, Any] = {}
    done = threading.Event()
    _jobs.put((fn, box, done))
    if not done.wait(timeout):
        box["abandoned"] = True
        return {"status": "error", "msg": "DCC busy: no answer from the main thread"}
    return box["result"]


def _flatten_export_result(result: Any) -> list[str]:
    """Best-effort: pull every written file path out of an export result."""
    files: list[str] = []
    textures = getattr(result, "textures", None)
    if isinstance(textures, dict):
        for paths in textures.values():
            for p in paths or []:
                files.append(str(p))
    return files


def _complete_config(config: dict[str, Any]) -> dict[str, Any]:
    """Fill what only Painter knows: every texture set of the open project when the
    backend sent no exportList (Painter exports nothing without one), and a preset
    given by name turned into its starter-assets resource URL."""
    import substance_painter.resource as _res  # noqa: PLC0415  loaded on use
    import substance_painter.textureset as _ts  # noqa: PLC0415  loaded on use

    cfg = dict(config)
    # Only the maps ticked in FLUX (their fileName in the preset), on every set, plus the
    # shader channels added on top (inline FLUX preset).
    maps = cfg.pop("fluxOutputMaps", None)
    skip_preset = cfg.pop("fluxSkipPreset", False)
    extra = cfg.pop("fluxExtraMaps", None)
    inline = set()
    for p in cfg.get("exportPresets") or []:
        inline.add(str(p.get("name")))
    if not cfg.get("exportList"):
        entries = []
        for ts in _ts.all_texture_sets():
            if not skip_preset:
                entry = {"rootPath": ts.name()}
                if maps:
                    entry["filter"] = {"outputMaps": list(maps)}
                entries.append(entry)
            if extra and inline:
                entries.append(
                    {"rootPath": ts.name(), "exportPreset": sorted(inline)[0], "filter": {"outputMaps": list(extra)}}
                )
        cfg["exportList"] = entries

    def _url(name: str) -> str:
        if not name or "://" in name or name in inline:
            return name
        # A studio preset installed by FLUX sits in the user's assets, a shipped one in
        # Painter's starter assets.
        for ctx in ("your_assets", "starter_assets"):
            try:
                for p in _sp_export.list_resource_export_presets():
                    rid = p.resource_id
                    if getattr(rid, "name", "") == name and getattr(rid, "context", ctx) == ctx:
                        return rid.url()
            except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
                break
        return _res.ResourceID(context="starter_assets", name=name).url()

    cfg["defaultExportPreset"] = _url(str(cfg.get("defaultExportPreset") or ""))
    for entry in cfg["exportList"]:
        if entry.get("exportPreset"):
            entry["exportPreset"] = _url(str(entry["exportPreset"]))
    return cfg


def _do_export(config: dict[str, Any]) -> dict[str, Any]:
    if not _SP_AVAILABLE:
        return {"status": "error", "msg": "substance_painter module not available"}
    try:
        import substance_painter.project as _project  # noqa: PLC0415  loaded on use

        if not _project.is_open():
            return {"status": "error", "msg": "Aucun projet ouvert dans Painter"}
        cfg = _complete_config(config)
        if not cfg["exportList"]:
            return {"status": "error", "msg": "Le projet Painter n'a aucun texture set"}
        _diag(f"export: sets={[e['rootPath'] for e in cfg['exportList']]} preset={cfg.get('defaultExportPreset')}")
        result = _sp_export.export_project_textures(cfg)
        files = _flatten_export_result(result)
        status = str(getattr(result, "status", ""))
        if not files:
            msg = str(getattr(result, "message", "") or status or "aucune map ecrite")
            _diag(f"export produced no file: {msg}")
            return {"status": "error", "msg": f"Export Painter vide : {msg}"}
        _diag(f"export ok: {len(files)} file(s)")
        return {"status": "ok", "files": files}
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _diag(f"export failed: {exc!r}")
        return {"status": "error", "msg": str(exc)}


def _project_path(project: Any) -> str:
    """The file of the open project, empty before its first save."""
    try:
        return str(project.file_path() or "")
    except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        return ""


def _do_info() -> dict[str, Any]:
    """Texture sets of the open project (Publisher: choose what to export)."""
    if not _SP_AVAILABLE:
        return {"status": "error", "msg": "substance_painter module not available"}
    try:
        import substance_painter.project as _project  # noqa: PLC0415  loaded on use
        import substance_painter.textureset as _ts  # noqa: PLC0415  loaded on use

        if not _project.is_open():
            return {"status": "ok", "project": "", "texture_sets": []}
        busy = _guard_busy(_project)
        if busy:
            return busy
        sets = []
        for ts in _ts.all_texture_sets():
            item = {"name": ts.name()}
            try:
                item["udim"] = bool(ts.has_uv_tiles())
            except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
                item["udim"] = False
            try:
                item["resolution"] = int(ts.get_resolution().width)
            except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
                item["resolution"] = 0
            sets.append(item)
        path = _project_path(_project)
        return {
            "status": "ok",
            "project": os.path.basename(path),
            "path": path,
            "modified": bool(_project.needs_saving()),
            "texture_sets": sets,
            "presets": _presets(),
            "channels": _channels(_ts),
        }
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        return {"status": "error", "msg": str(exc)}


def _map_label(file_name: str) -> str:
    """ "$textureSet_BaseColor(.$udim)" -> "BaseColor": the map part of an output name."""
    import re  # noqa: PLC0415  loaded on use

    label = re.sub(r"\([^)]*\)", "", str(file_name))  # optional groups
    label = re.sub(r"\$[A-Za-z]+", "", label).strip("_.- ")
    return label or str(file_name)


def _channel_map_name(ctype: str) -> str:
    """Painter's export name of a channel type: BaseColor -> baseColor, IOR -> ior."""
    raw = getattr(ctype, "name", str(ctype)).split(".")[-1]
    if raw.isupper():
        return raw.lower()
    return raw[:1].lower() + raw[1:]


def _channels(_ts: Any) -> list[dict[str, Any]]:
    """Every channel of every texture set's stack (2026-09-25: coat, anisotropy,
    user channels... were missing, the list only came from the export preset):
    [{"id": export map name, "label", "gray": one component}], deduplicated."""
    out: dict[str, dict[str, Any]] = {}
    for ts in _ts.all_texture_sets():
        try:
            stacks = ts.all_stacks() if hasattr(ts, "all_stacks") else [ts.get_stack()]
        except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            continue
        for stack in stacks:
            try:
                chans = stack.all_channels()
            except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
                continue
            for ctype, ch in chans.items():
                cid = _channel_map_name(ctype)
                if cid in out:
                    continue
                label = ""
                try:
                    label = ch.label() if hasattr(ch, "label") else ""
                except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
                    label = ""
                if not label:
                    import re as _re  # noqa: PLC0415  loaded on use

                    label = _re.sub(r"(?<!^)(?=[A-Z])", " ", getattr(ctype, "name", cid)).strip()
                gray = False
                try:
                    gray = "L" in str(ch.format()).split(".")[-1] and "RGB" not in str(ch.format())
                except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
                    gray = False
                out[cid] = {"id": cid, "label": str(label), "gray": bool(gray)}
    return sorted(out.values(), key=lambda c: c["label"].lower())


def _presets() -> list[dict[str, Any]]:
    """Export presets Painter really has (2026-09-25: "USD Preview Surface" was a
    guessed name Painter did not know), each with its output maps:
    [{"name", "url", "maps": [{"id": fileName, "label"}]}]."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(name: str, url: str, preset: Any) -> None:
        if not name or name in seen:
            return
        seen.add(name)
        maps = []
        try:
            for m in preset.list_output_maps() or []:
                fid = m.get("fileName") if isinstance(m, dict) else None
                if fid and all(x["id"] != fid for x in maps):
                    maps.append({"id": fid, "label": _map_label(fid)})
        except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            pass
        out.append({"name": str(name), "url": str(url or ""), "maps": maps})

    try:
        for p in _sp_export.list_resource_export_presets():
            rid = p.resource_id
            _add(getattr(rid, "name", ""), rid.url(), p)
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _diag(f"resource export presets unreadable: {exc!r}")
    try:
        for p in _sp_export.list_predefined_export_presets():
            _add(getattr(p, "name", ""), getattr(p, "url", ""), p)
    except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        _diag(f"predefined export presets unreadable: {exc!r}")
    return sorted(out, key=lambda x: x["name"].lower())


# ── Flows verbs (P6b step 9) ─────────────────────────────────────────────────


def _secret() -> str:
    """The machine secret copied next to this script at install (<script>.json)."""
    try:
        with open(os.path.splitext(os.path.abspath(__file__))[0] + ".json", encoding="utf-8") as fh:
            return str(json.load(fh).get("secret") or "")
    except (OSError, ValueError, NameError):
        return ""


def _guard_busy(_project: Any) -> dict | None:
    is_busy = getattr(_project, "is_busy", None)
    if is_busy is not None and is_busy():
        return {"status": "error", "msg": "Painter est occupe (calcul en cours), reessaie"}
    return None


def _api(fn: Any) -> Any:
    """Run fn(project module) on the main thread, errors as {"status": "error"}."""
    if not _SP_AVAILABLE:
        return {"status": "error", "msg": "substance_painter module not available"}

    def job() -> Any:
        try:
            import substance_painter.project as _project  # noqa: PLC0415  loaded on use

            return fn(_project)
        except Exception as exc:  # noqa: BLE001  a host API failure is reported or skipped, never raised
            _diag(f"verb failed: {exc!r}")
            return {"status": "error", "msg": str(exc)}

    return _on_main_thread(job)


def _do_open(cmd: dict[str, Any]) -> dict[str, Any]:
    path, mesh, discard = str(cmd.get("path") or ""), str(cmd.get("mesh") or ""), bool(cmd.get("discard"))
    if not path and not mesh:
        return {"status": "error", "msg": "open : path (.spp) ou mesh attendu"}

    def fn(_project: Any) -> Any:
        busy = _guard_busy(_project)
        if busy:
            return busy
        if _project.is_open():
            if _project.needs_saving() and not discard:
                return {
                    "status": "error",
                    "msg": "projet modifie non enregistre : enregistre-le ou coche discard_changes",
                }
            _project.close()
        if mesh:
            _project.create(mesh_file_path=mesh)
        else:
            _project.open(path)
        return {"status": "ok", "project": _project_path(_project)}

    return _api(fn)


def _do_save(cmd: dict[str, Any]) -> dict[str, Any]:
    def fn(_project: Any) -> Any:
        if not _project.is_open():
            return {"status": "error", "msg": "Aucun projet ouvert dans Painter"}
        busy = _guard_busy(_project)
        if busy:
            return busy
        if not _project_path(_project):
            return {"status": "error", "msg": "projet jamais enregistre : utilise spSaveAs"}
        _project.save()
        return {"status": "ok", "project": _project_path(_project)}

    return _api(fn)


def _do_save_as(cmd: dict[str, Any]) -> dict[str, Any]:
    path, copy = str(cmd.get("path") or ""), bool(cmd.get("copy"))
    if not path:
        return {"status": "error", "msg": "save_as : path attendu"}

    def fn(_project: Any) -> Any:
        if not _project.is_open():
            return {"status": "error", "msg": "Aucun projet ouvert dans Painter"}
        busy = _guard_busy(_project)
        if busy:
            return busy
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        if copy:
            _project.save_as_copy(path)
        else:
            _project.save_as(path)
        return {"status": "ok", "project": path}

    return _api(fn)


def _do_import(cmd: dict[str, Any]) -> dict[str, Any]:
    kind, path = str(cmd.get("kind") or "resource"), str(cmd.get("path") or "")
    if not path:
        return {"status": "error", "msg": "import : path attendu"}
    if kind == "resource":
        usage = str(cmd.get("usage") or "texture").upper()

        def fn(_project: Any) -> dict[str, Any]:
            import substance_painter.resource as _res  # noqa: PLC0415  loaded on use

            if not _project.is_open():
                return {"status": "error", "msg": "Aucun projet ouvert dans Painter"}
            if not hasattr(_res.Usage, usage):
                return {"status": "error", "msg": f"usage inconnu : {usage.lower()}"}
            res = _res.import_project_resource(path, getattr(_res.Usage, usage))
            return {"status": "ok", "url": str(res.identifier().url())}

        return _api(fn)
    if kind != "mesh":
        return {"status": "error", "msg": f"import : kind inconnu {kind} (mesh, resource)"}
    return _import_mesh(path)


def _unwrap_options(_project: Any) -> dict[str, Any]:
    """Painter refuses a model without UVs: it makes the missing ones, as its New project window does.
    Older versions do not have the option."""
    settings = getattr(_project, "AutoUnwrapSettings", None)
    if settings is None:
        return {}
    # Its defaults would also throw away the UVs the artist made.
    only_missing = settings(recompute_seams=False, recompute_uv_islands=False, recompute_packing=False)
    return {"auto_unwrap_settings": only_missing}


def _create_from_mesh(path: str) -> dict[str, Any]:
    """A new project on the model *path*; Painter loads it after the call, so its end is awaited here."""

    def create(_project: Any) -> Any:
        _project.create(mesh_file_path=path, settings=_project.Settings(**_unwrap_options(_project)))
        return {"status": "ok"}

    def progress(_project: Any) -> Any:
        return {"status": "ok", "ready": _project.is_in_edition_state(), "open": _project.is_open()}

    created = _api(create)
    if created.get("status") != "ok":
        return created
    for _ in range(int(_LOAD_TIMEOUT_S)):
        _time.sleep(1.0)
        found = _api(progress)
        if found.get("ready"):
            return {"status": "ok"}
        if not found.get("open"):
            break
    return {"status": "error", "msg": "Painter n'a pas pu charger ce modele : regarde son journal"}


def _import_mesh(path: str) -> dict[str, Any]:
    """The model of the open project becomes *path*; without a project, it starts one."""
    # reload_mesh is asynchronous: started on the main thread, its callback ends the wait here.
    done, box = threading.Event(), {}

    def on_status(status: Any) -> None:
        box["status"] = status
        done.set()

    def start(_project: Any) -> Any:
        busy = _guard_busy(_project)
        if busy:
            return busy
        if not _project.is_open():
            return {"status": "ok", "empty": True}
        _project.reload_mesh(path, _project.MeshReloadingSettings(**_unwrap_options(_project)), on_status)
        return {"status": "ok"}

    started = _api(start)
    if started.get("status") != "ok":
        return started
    if started.get("empty"):
        return _create_from_mesh(path)
    if not done.wait(_LOAD_TIMEOUT_S):
        return {"status": "error", "msg": "rechargement du mesh : pas de reponse de Painter (10 min)"}
    status = box.get("status")
    if "SUCCESS" not in str(status).upper():
        return {"status": "error", "msg": "Painter a refuse ce modele et garde l'ancien : regarde son journal"}
    return {"status": "ok"}


def _do_run(cmd: dict[str, Any]) -> dict[str, Any]:
    import hmac  # noqa: PLC0415  loaded on use
    import traceback  # noqa: PLC0415  loaded on use

    expected = _secret()
    if not expected or not hmac.compare_digest(str(cmd.get("secret") or ""), expected):
        return {
            "ok": False,
            "status": "error",
            "error": "secret du bridge refuse : reinstalle le bridge Painter depuis FLUX",
        }
    code = str(cmd.get("code") or "")

    def job() -> dict[str, Any]:
        ns = {"substance_painter": _sp, "__name__": "__flux_flow__"}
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


_VERBS = {"open": _do_open, "save": _do_save, "save_as": _do_save_as, "import": _do_import, "run": _do_run}


def _dispatch(cmd: dict[str, Any]) -> dict[str, Any]:
    action = cmd.get("action", "")
    if action in _VERBS:
        return _VERBS[action](cmd)
    if action == "info":
        return _on_main_thread(_do_info, timeout=20.0)
    if action == "ping":
        ver = getattr(_sp, "__version__", "") if _sp else ""
        return {"status": "ok", "version": f"Substance Painter {ver}".strip()}
    if action == "export":
        config = cmd.get("config", {})
        return _on_main_thread(lambda: _do_export(config))
    return {"status": "error", "msg": f"unknown action: {action}"}


def _handle(conn: socket.socket) -> None:
    try:
        buf = b""
        while b"\n" not in buf:
            chunk = conn.recv(4096)
            if not chunk:
                return
            buf += chunk
        cmd = json.loads(buf.split(b"\n")[0].decode("utf-8"))
        resp = _dispatch(cmd)
        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
    except Exception:  # noqa: BLE001  a host API failure is reported or skipped, never raised
        pass
    finally:
        with contextlib.suppress(OSError):
            conn.close()


def _listen(host: str, port: int) -> socket.socket:
    """Listening socket that owns its port alone. On Windows SO_REUSEADDR lets a second
    app (another copy, a stale bridge) bind the SAME port without error and steal part
    of the connections ("ne repond pas" at random): exclusive use there instead."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
        sock.listen(5)
    except OSError:
        sock.close()
        raise
    return sock


def _serve(sock: socket.socket) -> None:
    while True:
        try:
            conn, _ = sock.accept()
        except OSError:
            break
        threading.Thread(target=_handle, args=(conn,), daemon=True).start()


def start_plugin() -> None:  # Painter entry point
    global _server_sock
    if _server_sock is not None:
        return
    try:
        sock = _listen(HOST, PORT)
        _server_sock = sock
        threading.Thread(target=_serve, args=(sock,), daemon=True).start()
        _start_main_thread_pump()
        _diag(f"Substance Painter bridge listening on {HOST}:{PORT} (api={_SP_AVAILABLE})")
    except OSError as exc:
        _diag(
            f"Substance Painter bridge bind failed on {HOST}:{PORT}: {exc} (port pris : un autre Painter ouvert ? "
            f"netstat -ano | findstr {PORT})"
        )


def close_plugin() -> None:  # Painter entry point
    global _server_sock, _timer
    if _timer is not None:
        _timer.stop()
        _timer = None
    if _server_sock is not None:
        with contextlib.suppress(OSError):
            _server_sock.close()
        _server_sock = None


if __name__ == "__main__":
    start_plugin()

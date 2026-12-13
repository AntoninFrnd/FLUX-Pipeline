# uninstall.py - remove everything FLUX added to this machine (FLUX uninstaller).
#
# Run by the NSIS uninstaller ("Uninstall FLUX.exe" next to FLUX.exe) through
# `flux_backend.exe --uninstall-cleanup`, before the app files are deleted. Never run
# during an update (installer.nsh skips it). Settings > "Desinstaller FLUX" only
# launches that uninstaller, so there is a single cleanup path.
#
# Removed: what FLUX wrote into the DCCs (autostart blocks, bridges, plugins, HDAs,
# shelves, Houdini flux.json package / $FLUX, ZBrush PYTHONPATH entry, ZBrush UI,
# Painter presets), the Marvelous helper DLLs FLUX downloaded and FLUX temp logs.
# The app data dirs (%APPDATA%/FLUX, %APPDATA%/FluxPipeline, %LOCALAPPDATA%/FLUX) are
# deleted by NSIS once this process has exited (the backend logs into them).
#
# Never touched: Python and its packages (FLUX does not install Python; a package
# installed into the user's Python stays there), the DCCs themselves, the projects
# and the FLUX root folder, and the user's own content in shared startup files
# (only the FLUX block is cut out of userSetup.py / 123.py / init.py ...).

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from core.logger import get_logger
from dcc import api as dcc_api

log = get_logger(__name__)

# DCC key (config dcc_paths, dcc.api.autostart) -> label. Same set as routers/dcc.py.
_AUTOSTART_LABELS: dict[str, str] = {
    "maya":               "Maya",
    "nuke":               "Nuke",
    "zbrush":             "ZBrush",
    "substance_painter":  "Substance Painter",
    "substance_designer": "Substance Designer",
    "mari":               "Mari",
    "marvelous":          "Marvelous Designer",
    "unreal":             "Unreal Engine",
}

# Shown in Settings before uninstalling: what is left on the machine.
KEPT = [
    "Python et ses paquets (FLUX n'installe pas Python, rien n'y est retire)",
    "Les logiciels eux-memes (Maya, Houdini, Nuke, ZBrush, Substance, Mari, Marvelous...)",
    "Les projets et le dossier FLUX (DOSSIER_PROJETS, USER, CONFIG, FLUX_UPDATE, FLUX_DOC avec le manuel)",
    "Ton propre contenu dans userSetup.py, 123.py, init.py... (seul le bloc FLUX est retire)",
    "Un preset Painter FLUX que tu as modifie",
]


def app_data_dirs() -> list[Path]:
    """Per-user dirs FLUX itself writes (config, prefs, logs, staged HDAs, helper DLLs)."""
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return [appdata / "FLUX", appdata / "FluxPipeline", local / "FLUX"]


def _temp_traces() -> list[Path]:
    """FLUX bridge logs / reports / mailboxes in the temp dir."""
    tmp = Path(tempfile.gettempdir())
    try:
        return sorted(tmp.glob("flux_*"))
    except OSError:
        return []


def _exe(dcc_key: str) -> str | None:
    try:
        from core import config
        return (config.get("dcc_paths", {}) or {}).get(dcc_key)
    except Exception:  # config unreadable: every uninstall() works without an exe
        return None


def _autostart(dcc_key: str):
    return dcc_api.autostart(dcc_key)


# ── plan (read only) ─────────────────────────────────────────────────────────

def plan() -> dict:
    """What an uninstall would remove right now, and what it keeps. Reads only."""
    remove: list[dict] = []

    def add(label: str, paths: list) -> None:
        if paths:
            remove.append({"label": label, "paths": [str(p) for p in paths]})

    houdini = dcc_api.autostart("houdini")
    for prefs in houdini.all_user_prefs_dirs():
        add(f"Houdini {prefs.name[len('houdini'):]} ({prefs})", houdini.find_traces(prefs))

    for key, label in _AUTOSTART_LABELS.items():
        try:
            mod = _autostart(key)
            exe = _exe(key)
            if mod.is_installed(exe):
                startup = mod.get_startup_file(exe)
                add(f"{label} : bridge / autostart", [startup or label])
        except Exception as exc:
            log.warning("Uninstall plan: %s check failed: %s", label, exc)

    try:
        from features.shelf_manager import api as shelf_api
        for version in shelf_api.installed_dcc_versions("Maya"):
            add(f"Maya {version} : shelf FLUX", shelf_api.find_flux_maya_traces(version))
    except Exception as exc:
        log.warning("Uninstall plan: Maya shelves check failed: %s", exc)

    try:
        from features.shelf_manager import api as shelf_api
        for version in shelf_api.zbrush_versions():
            if shelf_api.zbrush_ui_is_installed(version):
                add(f"ZBrush {version} : interface FLUX", [f"ZBrush {version}"])
    except Exception as exc:
        log.warning("Uninstall plan: ZBrush UI check failed: %s", exc)

    try:
        add("Substance Painter : presets d'export FLUX", dcc_api.painter_installed_presets())
    except Exception as exc:
        log.warning("Uninstall plan: Painter presets check failed: %s", exc)

    add("Donnees de FLUX sur ce poste (config, preferences, logs)",
        [d for d in app_data_dirs() if d.exists()])
    add("Fichiers temporaires FLUX", _temp_traces())
    return {"remove": remove, "keep": KEPT}


# ── cleanup ──────────────────────────────────────────────────────────────────

def _step(report: list[dict], label: str, fn: Callable[[], object]) -> None:
    """Run one cleanup step; a failure is reported, never raised (keep uninstalling)."""
    try:
        detail = fn()
        report.append({"step": label, "ok": True, "detail": detail})
    except Exception as exc:  # noqa: BLE001 - one DCC must never block the others
        log.warning("Uninstall step %s failed: %s", label, exc)
        report.append({"step": label, "ok": False, "detail": str(exc)})


def _remove_houdini() -> list[str]:
    houdini = dcc_api.autostart("houdini")
    changed: list[str] = []
    for prefs in houdini.all_user_prefs_dirs():
        changed += houdini.purge_prefs_dir(prefs)
    return changed


def _remove_maya_shelves() -> list[str]:
    from features.shelf_manager import api as shelf_api
    removed: list[str] = []
    for version in shelf_api.installed_dcc_versions("Maya"):
        removed += shelf_api.remove_flux_maya_traces(version)
    return removed


def _remove_zbrush_ui() -> list[str]:
    from features.shelf_manager import api as shelf_api
    done: list[str] = []
    for version in shelf_api.zbrush_versions():
        ok, msg = shelf_api.remove_zbrush_ui(version)
        if ok:
            done.append(msg)
    return done


def _remove_painter_presets() -> list[str]:
    return dcc_api.painter_remove_presets()


def _remove_temp() -> list[str]:
    removed: list[str] = []
    for p in _temp_traces():
        try:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            removed.append(str(p))
        except OSError:
            continue    # a log still open by a running DCC: left to the OS temp cleanup
    return removed


def _remove_marvelous_pylib() -> str:
    d = dcc_api.marvelous_pylib_dir()
    if d.is_dir():
        shutil.rmtree(d)
        return str(d)
    return "absent"


def _startup_files() -> list[Path]:
    """Shared startup scripts of the other DCCs that may have held a FLUX block."""
    files: list[Path] = []
    for key in ("maya", "nuke", "mari"):
        try:
            files += dcc_api.startup_files(key)
        except Exception as exc:
            log.warning("Uninstall: %s startup files not listed: %s", _AUTOSTART_LABELS[key], exc)
    return files


def _drop_empty_startup_files() -> list[str]:
    """After the FLUX blocks are cut out, delete a startup script left empty: FLUX
    created it. One that still holds the user's own code is kept."""
    removed: list[str] = []
    for f in _startup_files():
        try:
            if f.is_file() and not f.read_text(encoding="utf-8", errors="replace").strip():
                f.unlink()
                removed.append(str(f))
        except OSError:
            continue
    return removed


def _remove_empty_docs_dir() -> list[str]:
    """Documents/FLUX (Marvelous bridge folder): drop the folders left empty."""
    base = dcc_api.documents_dir() / "FLUX"
    removed: list[str] = []
    if not base.is_dir():
        return removed
    for d in sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True) + [base]:
        try:
            if not any(d.iterdir()):
                d.rmdir()
                removed.append(str(d))
        except OSError:
            continue
    return removed


def run_cleanup() -> list[dict]:
    """Remove every FLUX trace from the DCCs and the temp dir. Returns the step report."""
    report: list[dict] = []
    _step(report, "houdini", _remove_houdini)
    for key in _AUTOSTART_LABELS:
        _step(report, key, lambda k=key: _autostart(k).uninstall(_exe(k)))
    _step(report, "empty_startup_files", _drop_empty_startup_files)
    _step(report, "maya_shelves", _remove_maya_shelves)
    _step(report, "zbrush_ui", _remove_zbrush_ui)
    _step(report, "painter_presets", _remove_painter_presets)
    _step(report, "marvelous_pylib", _remove_marvelous_pylib)
    _step(report, "documents_flux_dir", _remove_empty_docs_dir)
    _step(report, "temp", _remove_temp)
    return report


def run_cleanup_cli() -> int:
    """Entry of `flux_backend.exe --uninstall-cleanup`. Always exits 0: a failed step
    must not stop the uninstaller from removing the app itself."""
    report = run_cleanup()
    for row in report:
        line = f"[{'OK' if row['ok'] else 'ECHEC'}] {row['step']}: {row['detail']}"
        log.info("Uninstall %s", line)
        try:
            print(line, flush=True)
        except Exception:  # windowed exe: no console to print to
            pass
    return 0

"""Remove everything FLUX added to this machine (the FLUX uninstaller).

Run by the NSIS uninstaller ("Uninstall FLUX.exe" next to FLUX.exe) through `flux_backend.exe --uninstall-cleanup`,
before the app files are deleted. Never run during an update (installer.nsh skips it). Settings > "Desinstaller FLUX"
only launches that uninstaller, so there is a single cleanup path.

Removed: what FLUX wrote into the DCCs (autostart blocks, bridges, plugins, HDAs, shelves, Houdini flux.json package /
$FLUX, ZBrush PYTHONPATH entry, ZBrush UI, Painter presets), the Marvelous helper DLLs FLUX downloaded and FLUX temp
logs. The app data folders (%APPDATA%/FLUX, %APPDATA%/FluxPipeline, %LOCALAPPDATA%/FLUX) are deleted by NSIS once this
process has exited (the backend logs into them).

Never touched: Python and its packages (FLUX does not install Python; a package installed into the user's Python
stays there), the DCCs themselves, the projects and the FLUX root folder, and the user's own content in shared startup
files (only the FLUX block is cut out of userSetup.py / 123.py / init.py ...).
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from flux_runtime.logs import get_logger

from flux_system.core.ports import DccTools, ExePathOf, ShelfTools
from flux_system.infrastructure.machine_folders import app_data_dirs, temp_traces

log = get_logger(__name__)

# DCC key (user settings dcc_paths, DCC autostart driver) -> label. Same set as routers/dcc.py.
AUTOSTART_LABELS: dict[str, str] = {
    "maya": "Maya",
    "nuke": "Nuke",
    "zbrush": "ZBrush",
    "substance_painter": "Substance Painter",
    "substance_designer": "Substance Designer",
    "mari": "Mari",
    "marvelous": "Marvelous Designer",
    "unreal": "Unreal Engine",
}

# Shown in Settings before uninstalling: what is left on the machine.
KEPT = [
    "Python et ses paquets (FLUX n'installe pas Python, rien n'y est retire)",
    "Les logiciels eux-memes (Maya, Houdini, Nuke, ZBrush, Substance, Mari, Marvelous...)",
    "Les projets et le dossier FLUX (DOSSIER_PROJETS, user_spec, config, FLUX_UPDATE, FLUX_DOC avec le manuel)",
    "Ton propre contenu dans userSetup.py, 123.py, init.py... (seul le bloc FLUX est retire)",
    "Un preset Painter FLUX que tu as modifie",
]

# The shared startup scripts of these DCCs may have held a FLUX block.
_STARTUP_FILE_DCCS = ("maya", "nuke", "mari")

Step = Callable[[], object]


class Uninstaller:
    """What an uninstall would remove (plan) and the removal itself (run_cleanup)."""

    def __init__(
        self,
        dcc: DccTools,
        shelves: ShelfTools,
        exe_path: ExePathOf,
        app_data: Callable[[], list[Path]] = app_data_dirs,
        temp: Callable[[], list[Path]] = temp_traces,
    ) -> None:
        self._dcc = dcc
        self._shelves = shelves
        self._exe_path = exe_path
        self._app_data = app_data
        self._temp = temp

    # -- plan (read only) ---------------------------------------------------------------------------------------

    def plan(self) -> dict[str, Any]:
        """What an uninstall would remove right now, and what it keeps. Reads only."""
        remove: list[dict[str, Any]] = []

        def add(label: str, paths: list[Any]) -> None:
            if paths:
                remove.append({"label": label, "paths": [str(path) for path in paths]})

        houdini = self._dcc.houdini()
        for prefs in houdini.all_user_prefs_dirs():
            add(f"Houdini {prefs.name[len('houdini') :]} ({prefs})", houdini.find_traces(prefs))

        for key, label in AUTOSTART_LABELS.items():
            try:
                driver = self._dcc.autostart(key)
                exe = self._exe_path(key)
                if driver.is_installed(exe):
                    startup = driver.get_startup_file(exe)
                    add(f"{label} : bridge / autostart", [startup or label])
            except Exception as exc:  # noqa: BLE001  one DCC that cannot answer must not hide the others
                log.warning("Uninstall plan: %s check failed: %s", label, exc)

        try:
            for version in self._shelves.installed_dcc_versions("Maya"):
                add(f"Maya {version} : shelf FLUX", self._shelves.find_flux_maya_traces(version))
        except Exception as exc:  # noqa: BLE001  same reason
            log.warning("Uninstall plan: Maya shelves check failed: %s", exc)

        try:
            for version in self._shelves.zbrush_versions():
                if self._shelves.zbrush_ui_is_installed(version):
                    add(f"ZBrush {version} : interface FLUX", [f"ZBrush {version}"])
        except Exception as exc:  # noqa: BLE001  same reason
            log.warning("Uninstall plan: ZBrush UI check failed: %s", exc)

        try:
            add("Substance Painter : presets d'export FLUX", self._dcc.painter_installed_presets())
        except Exception as exc:  # noqa: BLE001  same reason
            log.warning("Uninstall plan: Painter presets check failed: %s", exc)

        add("Donnees de FLUX sur ce poste (config, preferences, logs)", [d for d in self._app_data() if d.exists()])
        add("Fichiers temporaires FLUX", self._temp())

        return {"remove": remove, "keep": KEPT}

    # -- cleanup ------------------------------------------------------------------------------------------------

    def run_cleanup(self) -> list[dict[str, Any]]:
        """Remove every FLUX trace from the DCCs and the temp folder. Returns the step report."""
        report: list[dict[str, Any]] = []

        self._step(report, "houdini", self._remove_houdini)
        for key in AUTOSTART_LABELS:
            self._step(report, key, lambda key=key: self._dcc.autostart(key).uninstall(self._exe_path(key)))
        self._step(report, "empty_startup_files", self._drop_empty_startup_files)
        self._step(report, "maya_shelves", self._remove_maya_shelves)
        self._step(report, "zbrush_ui", self._remove_zbrush_ui)
        self._step(report, "painter_presets", self._dcc.painter_remove_presets)
        self._step(report, "marvelous_pylib", self._remove_marvelous_pylib)
        self._step(report, "documents_flux_dir", self._remove_empty_documents_dir)
        self._step(report, "temp", self._remove_temp)

        return report

    def run_cleanup_cli(self) -> int:
        """Entry of `flux_backend.exe --uninstall-cleanup`. Always exits 0: a failed step must not stop the
        uninstaller from removing the app itself."""
        for row in self.run_cleanup():
            line = f"[{'OK' if row['ok'] else 'ECHEC'}] {row['step']}: {row['detail']}"
            log.info("Uninstall %s", line)

            try:
                sys.stdout.write(line + "\n")
                sys.stdout.flush()
            except (OSError, ValueError, AttributeError):  # windowed exe: no console to write to
                pass

        return 0

    def _step(self, report: list[dict[str, Any]], label: str, step: Step) -> None:
        """Run one cleanup step; a failure is reported, never raised (keep uninstalling)."""
        try:
            report.append({"step": label, "ok": True, "detail": step()})
        except Exception as exc:  # noqa: BLE001  one DCC must never block the others
            log.warning("Uninstall step %s failed: %s", label, exc)
            report.append({"step": label, "ok": False, "detail": str(exc)})

    def _remove_houdini(self) -> list[str]:
        houdini = self._dcc.houdini()
        changed: list[str] = []
        for prefs in houdini.all_user_prefs_dirs():
            changed += houdini.purge_prefs_dir(prefs)
        return changed

    def _remove_maya_shelves(self) -> list[str]:
        removed: list[str] = []
        for version in self._shelves.installed_dcc_versions("Maya"):
            removed += self._shelves.remove_flux_maya_traces(version)
        return removed

    def _remove_zbrush_ui(self) -> list[str]:
        done: list[str] = []
        for version in self._shelves.zbrush_versions():
            ok, message = self._shelves.remove_zbrush_ui(version)
            if ok:
                done.append(message)
        return done

    def _remove_temp(self) -> list[str]:
        removed: list[str] = []
        for trace in self._temp():
            try:
                if trace.is_dir():
                    shutil.rmtree(trace)
                else:
                    trace.unlink()
                removed.append(str(trace))
            except OSError:
                continue  # a log still open by a running DCC: left to the OS temp cleanup
        return removed

    def _remove_marvelous_pylib(self) -> str:
        folder = self._dcc.marvelous_pylib_dir()
        if folder.is_dir():
            shutil.rmtree(folder)
            return str(folder)
        return "absent"

    def _startup_files(self) -> list[Path]:
        """Shared startup scripts of the other DCCs that may have held a FLUX block."""
        files: list[Path] = []
        for key in _STARTUP_FILE_DCCS:
            try:
                files += self._dcc.startup_files(key)
            except Exception as exc:  # noqa: BLE001  one DCC that cannot list its files must not stop the others
                log.warning("Uninstall: %s startup files not listed: %s", AUTOSTART_LABELS[key], exc)
        return files

    def _drop_empty_startup_files(self) -> list[str]:
        """After the FLUX blocks are cut out, delete a startup script left empty: FLUX created it. One that still
        holds the user's own code is kept."""
        removed: list[str] = []
        for path in self._startup_files():
            try:
                if path.is_file() and not path.read_text(encoding="utf-8", errors="replace").strip():
                    path.unlink()
                    removed.append(str(path))
            except OSError:
                continue
        return removed

    def _remove_empty_documents_dir(self) -> list[str]:
        """Documents/FLUX (Marvelous bridge folder): drop the folders left empty."""
        base = self._dcc.documents_dir() / "FLUX"
        removed: list[str] = []
        if not base.is_dir():
            return removed

        deepest_first = sorted((p for p in base.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True)
        for folder in [*deepest_first, base]:
            try:
                if not any(folder.iterdir()):
                    folder.rmdir()
                    removed.append(str(folder))
            except OSError:
                continue
        return removed

"""Install / uninstall the dcc_side script of an extension bridge (P6c,
01_ARCHITECTURE §12 "Installation").

  target   bridge.yml install.target: ~, %VAR%, $VAR and {exe_dir} expanded, absolute
  files    bridge.yml install.files, copied from <bridge>/dcc_side/ into target
  config   <script>.json next to each copied .py (soft, label, ports or mailbox): the
           templates read it, several bridges can share one startup folder
  receipt  .flux_bridge_<soft>.install.json in target: what FLUX wrote (sha256) and the
           backups it made, so uninstall removes only FLUX's files and restores the rest

Never a silent overwrite: a different file FLUX did not write is a conflict; it is
replaced only with overwrite=True, after a backup (<name>.flux_backup_<stamp>). A file
changed after install is left in place by uninstall (reported). Every path is contained:
sources in dcc_side/, destinations in target.
install_all_entries() plugs the extensions into "Installer tous les bridges"
(features/launcher/bridges.install_all_bridges: modules exposing install(exe)).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from flux_flows.bridges.extension import BridgeManifest, Extension

_WIN_VAR = re.compile(r"%([A-Za-z0-9_]+)%")


class InstallError(ValueError):
    """A bridge that cannot be installed here (message shown as is)."""


@dataclass
class _Report:
    """What an uninstall did, file by file."""

    removed: list[str] = field(default_factory=list[str])
    kept: list[str] = field(default_factory=list[str])
    restored: list[str] = field(default_factory=list[str])


def status(ext: Extension, exe: str | None = None) -> dict[str, Any]:
    """{target, state: installed | partial | absent | outdated | error, files, error}."""
    try:
        target = target_dir(ext, exe)
        rows = _states(ext, target)
    except (InstallError, OSError) as exc:
        return {"target": None, "state": "error", "files": [], "error": str(exc)}

    kinds: set[str] = set()
    for row in rows:
        kinds.add(row["state"])
    return {"target": str(target), "state": _overall_state(kinds), "files": rows, "error": None}


def install(ext: Extension, exe: str | None = None, *, overwrite: bool = False) -> dict[str, Any]:
    """Copy the bridge. {success, message, target, conflicts, backups}.

    A conflict without *overwrite* changes nothing: the caller asks the user, then calls again.
    """
    if not ext.ok:
        message = "; ".join(ext.errors) or "bridge invalide"
        return {"success": False, "message": message, "conflicts": [], "backups": [], "target": None}
    try:
        target = target_dir(ext, exe)
        payload = _payload(ext, target)
        rows: dict[str, dict[str, str]] = {}
        for row in _states(ext, target):
            rows[row["name"]] = row
    except (InstallError, OSError) as exc:
        return {"success": False, "message": str(exc), "conflicts": [], "backups": [], "target": None}

    conflicts: list[str] = []
    for name, row in rows.items():
        if row["state"] == "conflict":
            conflicts.append(name)
    if conflicts and not overwrite:
        message = (
            f"{len(conflicts)} fichier(s) different(s) deja present(s) dans {target} : "
            f"{', '.join(conflicts)}. Confirmer pour les remplacer (une sauvegarde est faite)."
        )
        return {"success": False, "target": str(target), "conflicts": conflicts, "backups": [], "message": message}

    receipt = _receipt(target, ext.soft)
    backups: list[str] = []
    stamp = time.strftime("%Y%m%d_%H%M%S")
    try:
        target.mkdir(parents=True, exist_ok=True)
        for name, destination, data in payload:
            entry: dict[str, str] = dict(receipt["files"].get(name) or {})
            state = rows[name]["state"]
            if state == "conflict":
                backup = destination.with_name(f"{destination.name}.flux_backup_{stamp}")
                shutil.copy2(destination, backup)
                backups.append(str(backup))
                entry["backup"] = backup.name
            if state != "same":
                _replace_file(destination, data)
            entry["sha256"] = _sha(data)
            receipt["files"][name] = entry
        receipt.update(soft=ext.soft, installed_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        _write_receipt(target, ext.soft, receipt)
    except OSError as exc:
        return {
            "success": False,
            "message": f"installation interrompue : {exc}",
            "target": str(target),
            "conflicts": conflicts,
            "backups": backups,
        }

    message = f"{_manifest(ext).label} : bridge installe dans {target}"
    if backups:
        message += f" ({len(backups)} sauvegarde(s))"
    return {"success": True, "target": str(target), "conflicts": conflicts, "backups": backups, "message": message}


def uninstall(ext: Extension, exe: str | None = None) -> dict[str, Any]:
    """Remove what FLUX wrote (receipt) and restore the backups.

    A file changed since the install is kept and reported. {success, message, removed, kept,
    restored}.
    """
    if ext.manifest is None:
        return _refused("; ".join(ext.errors))
    try:
        target = target_dir(ext, exe)
    except InstallError as exc:
        return _refused(str(exc))

    receipt = _receipt(target, ext.soft)
    report = _Report()
    for name, entry in sorted(receipt["files"].items()):
        _remove_one(target, name, entry, report)
    with contextlib.suppress(OSError):
        (target / receipt_name(ext.soft)).unlink()

    label = ext.manifest.label
    if not receipt["files"]:
        message = f"{label} : rien a desinstaller dans {target}"
        return {"success": True, "message": message, "removed": [], "kept": [], "restored": []}

    message = f"{label} : {len(report.removed)} fichier(s) retire(s)"
    if report.restored:
        message += f", {len(report.restored)} restaure(s)"
    if report.kept:
        message += f", garde(s) car modifie(s) depuis l'installation : {', '.join(report.kept)}"
    return {
        "success": True,
        "message": message,
        "removed": report.removed,
        "kept": report.kept,
        "restored": report.restored,
    }


def install_all_entries() -> tuple[dict[str, str], dict[str, _Adapter]]:
    """({key: exe}, {key: adapter}) of the valid extensions, merged into install-all.

    Skipped (not detected) when exe_hints find nothing; a bridge without exe_hints and without
    {exe_dir} always installs.
    """
    from flux_flows.bridges import extension  # noqa: PLC0415  <looked up at the call, tests patch it>

    installed: dict[str, str] = {}
    modules: dict[str, _Adapter] = {}
    for ext in extension.load_all():
        if not ext.ok:
            continue
        manifest = _manifest(ext)
        key = f"{manifest.label} (extension)"
        exe = extension.find_exe(ext)
        needs_no_exe = not manifest.exe_hints and "{exe_dir}" not in manifest.install.target
        if exe or needs_no_exe:
            installed[key] = exe or "-"
        modules[key] = _Adapter(ext)
    return installed, modules


class _Adapter:
    """The install(exe) contract of install_all_bridges for one extension (no overwrite)."""

    def __init__(self, ext: Extension) -> None:
        self.ext = ext

    def install(self, exe: str) -> dict[str, Any]:
        result = install(self.ext, exe)
        if result["conflicts"] and not result["success"]:
            result["message"] += " Installer depuis Flows > Bridges."
        return {"success": result["success"], "message": result["message"]}


def receipt_name(soft: str) -> str:
    return f".flux_bridge_{soft}.install.json"


def target_dir(ext: Extension, exe: str | None = None) -> Path:
    """The folder the soft loads the script from. InstallError when it cannot be resolved."""
    manifest = _manifest(ext)
    raw = manifest.install.target
    if "{exe_dir}" in raw:
        if not exe:
            raise InstallError(f"{manifest.label} : executable introuvable (exe_hints), {{exe_dir}} inconnu")
        raw = raw.replace("{exe_dir}", str(Path(exe).parent))
    path = _expand(raw)
    if "%" in path or "$" in path:
        raise InstallError(f"install.target `{raw}` : variable d'environnement inconnue")
    if not Path(path).is_absolute():
        raise InstallError(f"install.target `{raw}` : doit donner un chemin absolu")
    return Path(path)


def config_for(ext: Extension) -> dict[str, Any]:
    """What the template script reads in the <script>.json copied next to it."""
    manifest = _manifest(ext)
    config: dict[str, Any] = {
        "soft": manifest.soft,
        "label": manifest.label,
        "transport": manifest.transport,
        "port_base": manifest.port_range[0],
        "port_count": manifest.port_range[1],
    }
    if manifest.mailbox:
        config["mailbox"] = manifest.mailbox
    return config


def _manifest(ext: Extension) -> BridgeManifest:
    """The manifest of a bridge the caller knows to have one."""
    return cast(BridgeManifest, ext.manifest)


def _expand(text: str) -> str:
    text = _WIN_VAR.sub(lambda match: os.environ.get(match.group(1), match.group(0)), text)
    return os.path.expanduser(os.path.expandvars(text))


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str | None:
    try:
        return _sha(path.read_bytes())
    except OSError:
        return None


def _payload(ext: Extension, target: Path) -> list[tuple[str, Path, bytes]]:
    """(name, destination, bytes) of every file FLUX writes: the sources and their config."""
    sources = ext.folder / "dcc_side"
    files: list[tuple[str, Path, bytes]] = []
    config = (json.dumps(config_for(ext), indent=2) + "\n").encode("utf-8")
    for name in _manifest(ext).install.files:
        source = sources / name
        if not _inside(source, sources):
            raise InstallError(f"`{name}` sort de dcc_side/")
        if not source.is_file():
            raise InstallError(f"`{name}` absent de {sources}")
        destination = target / name
        if not _inside(destination, target):
            raise InstallError(f"`{name}` sortirait de {target}")
        files.append((name, destination, source.read_bytes()))
        if name.endswith(".py"):
            config_name = name[:-3] + ".json"
            files.append((config_name, target / config_name, config))
    return files


def _receipt(target: Path, soft: str) -> dict[str, Any]:
    empty: dict[str, Any] = {"soft": soft, "files": {}}
    try:
        data: object = json.loads((target / receipt_name(soft)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty
    if not isinstance(data, dict):
        return empty
    receipt = cast("dict[str, Any]", data)
    if not isinstance(receipt.get("files"), dict):
        return empty
    return receipt


def _write_receipt(target: Path, soft: str, data: dict[str, Any]) -> None:
    path = target / receipt_name(soft)
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(partial, path)


def _replace_file(destination: Path, data: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".flux_tmp")
    partial.write_bytes(data)
    os.replace(partial, destination)


def _states(ext: Extension, target: Path) -> list[dict[str, str]]:
    owned: dict[str, dict[str, str]] = _receipt(target, ext.soft)["files"]
    rows: list[dict[str, str]] = []
    for name, destination, data in _payload(ext, target):
        current = _file_sha(destination)
        if current is None:
            state = "missing"
        elif current == _sha(data):
            state = "same"
        elif (owned.get(name) or {}).get("sha256") == current:
            state = "outdated"  # FLUX's own older copy: updated without asking
        else:
            state = "conflict"  # not FLUX's: never replaced silently
        rows.append({"name": name, "path": str(destination), "state": state})
    return rows


def _overall_state(kinds: set[str]) -> str:
    if kinds == {"same"}:
        return "installed"
    if kinds == {"missing"}:
        return "absent"
    if "conflict" in kinds:
        return "conflict"
    if kinds <= {"same", "outdated"}:
        return "outdated"
    return "partial"


def _remove_one(target: Path, name: str, entry: dict[str, str], report: _Report) -> None:
    """Remove one file of the receipt, or keep it when it is no longer the one FLUX wrote."""
    destination = target / name
    if not _inside(destination, target):
        report.kept.append(name)
        return
    current = _file_sha(destination)
    if current is not None and current != entry.get("sha256"):
        report.kept.append(name)
        return
    try:
        if current is not None:
            destination.unlink()
            report.removed.append(name)
        backup = target / str(entry.get("backup") or "")
        if entry.get("backup") and _inside(backup, target) and backup.is_file():
            os.replace(backup, destination)
            report.restored.append(name)
    except OSError:
        report.kept.append(name)


def _refused(message: str) -> dict[str, Any]:
    return {"success": False, "message": message, "removed": [], "kept": [], "restored": []}

# publish_note.py — the note of a published file (N7): who, when, what, from modif_logs.json.
#
# A publish writes one entry per version in modif_logs.json of its folder (append_log):
# {"name": base, "date", "time", "version", "modification", "user"}. A regenerated USD
# asset writes "asset USD regenere : rig v001, look v002, ..." (its departments). Clicking
# a published file (LAST, a vNNN folder or a file inside it) shows the note of that
# version, and the history of the base (newest first).

from __future__ import annotations

from pathlib import Path
from typing import Any

from flux_naming.naming import get_base_name, is_version_label, parse_version, split_extension
from core.publish_store.modif_log import read_logs

_SIDE_SUFFIXES = (".flux.json", ".link")


def _is_version_dir(name: str) -> bool:
    return parse_version(name) is not None


def _base_and_version(target: Path) -> tuple[str, str | None]:
    """(base, "vNNN" | None) of a published file or version folder. None = LAST (ADR 0097).

    vNNN/ folder -> base of the files inside; last/<base>_last.ext[.link|.flux.json] -> (base, None);
    vNNN/<base>_vNNN.ext or a frame of vNNN/ -> (base, "vNNN").
    """
    if target.is_dir():
        if _is_version_dir(target.name):
            for p in sorted(target.iterdir()):
                if p.is_file():
                    return _base_and_version(p)[0], target.name
            return "", target.name
        return "", None
    name = target.name
    for suffix in _SIDE_SUFFIXES:
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    stem, _ext = split_extension(name)
    stem = stem.split(".", 1)[0]          # frame number of a sequence (x_v003.1001.exr)
    last_slot = stem.rsplit("_", 1)[-1]
    version = last_slot if is_version_label(last_slot) and parse_version(last_slot) else None
    if version is None and _is_version_dir(target.parent.name):
        version = target.parent.name
    return get_base_name(stem), version


def _log_folder(target: Path) -> Path:
    """The {variant} folder holding modif_logs.json for a file / folder under it."""
    folder = target if target.is_dir() else target.parent
    if _is_version_dir(folder.name) or folder.name == "last":
        return folder.parent
    return folder


def publish_notes(project_path: str | Path, rel_path: str) -> dict[str, Any]:
    """{"base", "version", "latest": entry | None, "history": [entries newest first]}.

    Looks for modif_logs.json in the file's folder and up to two parents (the log lives
    in the publish folder, a file can sit in a version folder below it)."""
    project = Path(project_path)
    target = project / str(rel_path).replace("\\", "/")
    base, version = _base_and_version(target)
    start = target if target.is_dir() else target.parent
    history: list[dict] = []
    for folder in (start, start.parent, start.parent.parent):
        if project not in (folder, *folder.parents):
            break
        history = [e for e in read_logs(folder)
                   if str(e.get("name", "")) == base or str(e.get("name", "")).startswith(base + "_")]
        if history:
            break
    latest = None
    if history:
        latest = next((e for e in history if e.get("version") == version), None) if version else history[0]
    return {"base": base, "version": version, "latest": latest, "history": history}


def file_log(project_path: str | Path, rel_path: str) -> dict[str, Any]:
    """Raw modif_logs.json entries touching *rel_path*, plus the folder's full log.

    Broader than publish_notes: even a file that is not a matching publish output
    (a random source file next to a modif_logs.json, a stale name...) still gets
    the folder's raw entries returned so the artist sees SOMETHING when clicking
    it in the Folder Manager.

    Returns {
        "base", "version",
        "matched":    [entries where name matches the file's base, newest first],
        "folder_log": [ALL entries in modif_logs.json of the file's own folder],
        "folder_path": str,
    }
    """
    project = Path(project_path)
    target = project / str(rel_path).replace("\\", "/")
    base, version = _base_and_version(target)
    own_folder = _log_folder(target)

    matched: list[dict] = []
    for folder in (own_folder, own_folder.parent, own_folder.parent.parent):
        if project not in (folder, *folder.parents):
            break
        found = [e for e in read_logs(folder)
                 if str(e.get("name", "")) == base or str(e.get("name", "")).startswith(base + "_")]
        if found:
            matched = found
            break

    folder_log = read_logs(own_folder)
    return {
        "base":        base,
        "version":     version,
        "matched":     matched,
        "folder_log":  folder_log,
        "folder_path": str(own_folder),
    }

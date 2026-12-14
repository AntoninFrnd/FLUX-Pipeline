"""Reference media (/ref) of the Production tab's step / task embed zone, and the published previews of a shot.

Layout on disk, at the root of a step or task folder:

    <step_or_task_root>/ref/
        v001.mp4     every deposit, versioned, zero-padded
        v002.png
        last.png     a copy of the most recent deposit (what the UI shows)

The UI shows last by default; older versions are listed from the folder's modif log (retake 10): every deposit
appends one entry (vNNN file, author, date, the dropped file's name), the same publication log the Publisher and
the Folder Manager "LOG JSON" panel use.
"""

from __future__ import annotations

import contextlib
import re
import shutil
from pathlib import Path
from typing import Any

from flux_naming.constants import LAST_LABEL, REF_DIR
from flux_naming.naming import format_token

from flux_production.core.entity_paths import resolve_step_root
from flux_production.core.media import (
    ALLOWED_EXTS,
    BROWSER_PLAYABLE_EXTS,
    MAX_DEPOSIT_BYTES,
    PUBLISH_LAST_STEM,
    PUBLISH_VERSION_STEM,
    REF_FILE_NAME,
    VERSION_DIR,
    kind_for_ext,
    version_label,
    version_number,
)
from flux_production.core.ports import ModifLog, ResolveRel, TokenBook
from flux_production.infrastructure.entity_folders import is_inside

MediaInfo = dict[str, Any]

# How deep a last/ folder may sit below a step or task folder: {task}/{variant}/last.
LAST_DIR_DEPTH = 2


class RefMedia:
    """The /ref zones of one pipe, over its tokens, its publication logs and its project-relative path routing."""

    def __init__(self, tokens: TokenBook, modif_log: ModifLog, resolve_rel: ResolveRel) -> None:
        self._tokens = tokens
        self._modif_log = modif_log
        self._resolve_rel = resolve_rel

    def resolve_ref_root(
        self,
        project_path: Path,
        kind: str,
        type_: str = "",
        name: str = "",
        seq: str = "",
        shot: str = "",
        step: str = "",
        task: str = "",
    ) -> str:
        """Project-relative root of a step / task, where its /ref lives (ADR 0097 layout)."""
        project_path = Path(project_path)
        tokens = self._tokens.load(project_path)
        return resolve_step_root(project_path, tokens, kind, type_, name, seq, shot, step, task)

    def deposit(self, project_path: Path, rel_path: str, filename: str, data: bytes, user: str = "") -> MediaInfo:
        """Store *data* as the next version, refresh last and log it; return the last file's info."""
        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_EXTS:
            raise ValueError(f"Format non supporté : {ext or '(aucune extension)'}")
        if not data:
            raise ValueError("Fichier vide")
        if len(data) > MAX_DEPOSIT_BYTES:
            raise ValueError("Fichier trop volumineux (max 500 Mo)")

        ref_dir = self._ref_dir(project_path, rel_path)
        ref_dir.mkdir(parents=True, exist_ok=True)

        version = version_label(_next_version(ref_dir))
        (ref_dir / f"{version}{ext}").write_bytes(data)

        # last is a single file: drop any previous last.* (the extension may change).
        _drop_last(ref_dir)
        last_name = f"{LAST_LABEL}{ext}"
        (ref_dir / last_name).write_bytes(data)

        # The publication relation the version list reads (never the file names alone).
        self._modif_log.append(ref_dir, f"{version}{ext}", version, Path(filename).name, user or "unknown")
        return {"ok": True, "version": version, "file": last_name, "ext": ext, "kind": kind_for_ext(ext)}

    def versions(self, project_path: Path, rel_path: str) -> list[MediaInfo]:
        """Every deposited version of a /ref zone, newest first.

        Source of truth: the folder's modif log (one entry per deposit). Each entry says whether its file is still
        on disk (`available`) and whether the renderer can play it (`playable`). Files that predate the log are
        listed too, flagged `logged: False`, so nothing silently disappears. `latest` marks the version last is a
        copy of.
        """
        ref_dir = self._ref_dir(project_path, rel_path)
        if not ref_dir.exists():
            return []

        on_disk = _version_files(ref_dir)
        rows: dict[str, MediaInfo] = {}

        for entry in self._modif_log.read(ref_dir):
            name = str(entry.get("name") or "")
            number = version_number(Path(name).stem)
            # The newest entry wins for a reused name.
            if number is None or name.lower() in rows:
                continue
            row = _version_row(name, number, available=name.lower() in on_disk, logged=True)
            row.update(
                user=entry.get("user", ""),
                date=entry.get("date", ""),
                time=entry.get("time", ""),
                source_name=entry.get("modification", ""),
            )
            rows[name.lower()] = row

        for key, path in on_disk.items():
            if key not in rows:
                rows[key] = _version_row(path.name, version_number(path.stem) or 0, available=True, logged=False)

        result = sorted(rows.values(), key=lambda row: row["num"], reverse=True)
        newest = next((row for row in result if row["available"]), None)
        for row in result:
            row["latest"] = row is newest
            del row["num"]
        return result

    def latest(self, project_path: Path, rel_path: str) -> MediaInfo | None:
        """The current last file's info, None when the zone has none yet."""
        ref_dir = self._ref_dir(project_path, rel_path)
        if not ref_dir.exists():
            return None
        for path in sorted(ref_dir.glob(f"{LAST_LABEL}.*")):
            if path.is_file():
                ext = path.suffix.lower()
                return {"file": path.name, "ext": ext, "kind": kind_for_ext(ext)}
        return None

    def resolve_file(self, project_path: Path, rel_path: str, name: str) -> Path:
        """A ref file (last.* or vNNN.*), resolved safely for streaming or export."""
        if not name or not REF_FILE_NAME.match(name):
            raise ValueError("Nom de fichier invalide")
        if Path(name).suffix.lower() not in ALLOWED_EXTS:
            raise ValueError("Format non supporté")

        ref_dir = self._ref_dir(project_path, rel_path)
        target = (ref_dir / name).resolve()
        if target.parent != ref_dir:
            raise ValueError("Chemin non autorisé")
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(name)
        return target

    def delete_version(self, project_path: Path, rel_path: str, name: str) -> MediaInfo:
        """Delete one vNNN file of a /ref zone (never last by name, never outside /ref).

        last is then re-pointed to the newest remaining version, or cleared when none is left. The modif log is
        kept (the row stays listed as unavailable).
        """
        if version_number(Path(name or "").stem) is None:
            raise ValueError("Seules les versions vNNN peuvent être supprimées")
        target = self.resolve_file(project_path, rel_path, name)
        target.unlink()
        last = _repoint_last(target.parent)
        return {"ok": True, "deleted": name, "last": last}

    def restore_version(self, project_path: Path, rel_path: str, name: str, user: str = "") -> MediaInfo:
        """Make an older version the last one, by depositing a copy of it as the next version."""
        if version_number(Path(name or "").stem) is None:
            raise ValueError("Seules les versions vNNN peuvent être restaurées")
        source = self.resolve_file(project_path, rel_path, name)
        return self.deposit(project_path, rel_path, source.name, source.read_bytes(), user)

    def export_to(self, project_path: Path, rel_path: str, name: str, dest_path: str) -> Path:
        """Copy a ref file to a destination the artist chose (download button)."""
        source = self.resolve_file(project_path, rel_path, name)
        destination = Path(dest_path)
        if not destination.suffix:
            destination = destination.with_suffix(source.suffix)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        return destination

    def resolve_publish_file(self, project_path: Path, rel_dir: str, name: str) -> Path:
        """A published image / video, resolved for streaming.

        *rel_dir* is the variant folder, *name* ``last/<base>_last.ext`` or ``vNNN/<base>_vNNN.ext``.
        """
        folder_name, _, file_name = (name or "").partition("/")
        if not file_name or "/" in file_name or "\\" in name:
            raise ValueError("Nom de fichier invalide")
        if Path(file_name).suffix.lower() not in ALLOWED_EXTS or not _is_publish_name(folder_name, file_name):
            raise ValueError("Nom de fichier invalide")

        root = project_path.resolve()
        folder = (project_path / _clean_rel(rel_dir) / folder_name).resolve()
        if not is_inside(folder, root):
            raise ValueError("Chemin non autorisé")
        target = (folder / file_name).resolve()
        if target.parent != folder:
            raise ValueError("Chemin non autorisé")
        if not target.is_file():
            raise FileNotFoundError(name)
        return target

    def resolve_clip_media(self, project_path: Path, media: dict[str, Any]) -> Path:
        """A media picked for the auto edit, re-resolved from its project-relative location (never a client path)."""
        rel, name = str(media.get("rel_path") or ""), str(media.get("file") or "")
        if media.get("source") == "publish":
            return self.resolve_publish_file(project_path, rel, name)
        return self.resolve_file(project_path, rel, name)

    def shot_previews(self, project_path: Path, seq: str, shot: str, steps: list[str]) -> list[MediaInfo]:
        """The last media of each step of a shot, in the order of *steps*.

        Used by the Production Timeline (click on a shot) and the auto edit: one entry per step that holds an
        image or a video, with its project-relative root (to stream it) and its absolute path (for Keyframe Pro).
        Per step the /ref entry (`source: "ref"`) comes first, then the newest published image / video
        (`source: "publish"`) when both exist; the front picks the origin. Each entry lists its `versions`
        ({version, file}, newest first).
        """
        previews: list[MediaInfo] = []
        seen: set[str] = set()

        for wanted in steps:
            step = format_token(wanted)
            if not step or step in seen:
                continue
            seen.add(step)

            rel = self.resolve_ref_root(project_path, "shot", seq=seq, shot=shot, step=step)
            try:
                ref_preview = self._ref_preview(project_path, rel, step)
            except ValueError:
                continue
            if ref_preview:
                previews.append(ref_preview)

            try:
                published = self._latest_publish_media(project_path, rel)
            except (ValueError, OSError):
                published = None
            if published:
                previews.append({"step": step, **published})

        return previews

    def _ref_preview(self, project_path: Path, rel: str, step: str) -> MediaInfo | None:
        info = self.latest(project_path, rel)
        if not info:
            return None

        versions = self.versions(project_path, rel)
        top = next((version for version in versions if version["latest"]), None)
        return {
            "step": step,
            "rel_path": rel,
            **info,
            "version": top["version"] if top else "",
            "version_file": top["file"] if top else "",
            "version_count": len(versions),
            "abs_path": str(self._ref_dir(project_path, rel) / info["file"]),
            "source": "ref",
            "versions": [
                {"version": version["version"], "file": version["file"]} for version in versions if version["available"]
            ],
        }

    def _latest_publish_media(self, project_path: Path, root_rel: str) -> MediaInfo | None:
        """Newest published image / video (`last/<base>_last.<ext>`) below a step / task folder.

        Returns the shot_previews fields with `source: "publish"`, `rel_path` the variant folder and every file
        name relative to it (`last/<f>`, `vNNN/<f>`): what the publish scope of the file stream serves.
        """
        root = self._ref_dir(project_path, root_rel).parent
        if not root.is_dir():
            return None

        best = _newest_last_file(root)
        if best is None:
            return None

        variant = best.parent.parent
        prefix_match = PUBLISH_LAST_STEM.match(best.stem)
        prefix = prefix_match.group("prefix") if prefix_match else ""
        ext = best.suffix.lower()
        by_number = _published_versions(variant, prefix, ext)
        top = max(by_number) if by_number else 0

        return {
            "rel_path": variant.resolve().relative_to(project_path.resolve()).as_posix(),
            "file": f"{LAST_LABEL}/{best.name}",
            "ext": ext,
            "kind": kind_for_ext(ext),
            "version": version_label(top) if top else "",
            "version_file": by_number.get(top, ""),
            "version_count": len(by_number),
            "abs_path": str(best),
            "source": "publish",
            "versions": [
                {"version": version_label(number), "file": by_number[number]}
                for number in sorted(by_number, reverse=True)
            ],
        }

    def _ref_dir(self, project_path: Path, rel_path: str) -> Path:
        """<project>/<rel_path>/ref, refusing any escape from the project."""
        rel = (rel_path or "").strip().strip("/").replace("\\", "/")
        # resolve_rel: the Production thumbnails ("_production/...") live in the setup folder.
        base = self._resolve_rel(project_path, rel) if rel else project_path
        ref_dir = (base / REF_DIR).resolve()
        project = project_path.resolve()
        if not is_inside(ref_dir, project) and ref_dir != project:
            raise ValueError("Chemin non autorisé")
        return ref_dir


def _clean_rel(rel: str) -> str:
    """Forward slashes, repeats collapsed, no leading / trailing slash."""
    rel = re.sub(r"/+", "/", (rel or "").replace("\\", "/"))
    return rel.strip("/")


def _next_version(ref_dir: Path) -> int:
    """Next vNNN number (1-based) after what the ref folder already holds."""
    if not ref_dir.exists():
        return 1
    highest = 0
    for path in ref_dir.iterdir():
        number = version_number(path.stem) if path.is_file() else None
        if number is not None:
            highest = max(highest, number)
    return highest + 1


def _drop_last(ref_dir: Path) -> None:
    for old in ref_dir.glob(f"{LAST_LABEL}.*"):
        # A last file held open by a player stays; the new deposit still lands.
        with contextlib.suppress(OSError):
            old.unlink()


def _repoint_last(ref_dir: Path) -> str:
    """Make last a copy of the newest remaining vNNN file, or clear it; return the last file name ("" = none)."""
    _drop_last(ref_dir)

    best: tuple[int, Path] | None = None
    for path in ref_dir.iterdir():
        number = version_number(path.stem)
        if not path.is_file() or number is None or path.suffix.lower() not in ALLOWED_EXTS:
            continue
        if best is None or number > best[0]:
            best = (number, path)
    if best is None:
        return ""

    last = ref_dir / f"{LAST_LABEL}{best[1].suffix.lower()}"
    shutil.copy2(best[1], last)
    return last.name


def _version_files(ref_dir: Path) -> dict[str, Path]:
    """{lowercase file name: path} of the vNNN files of a ref folder."""
    found: dict[str, Path] = {}
    for path in ref_dir.iterdir():
        if path.is_file() and version_number(path.stem) is not None and path.suffix.lower() in ALLOWED_EXTS:
            found[path.name.lower()] = path
    return found


def _version_row(name: str, number: int, available: bool, logged: bool) -> MediaInfo:
    ext = Path(name).suffix.lower()
    return {
        "version": version_label(number),
        "num": number,
        "file": name,
        "ext": ext,
        "kind": kind_for_ext(ext),
        "user": "",
        "date": "",
        "time": "",
        "source_name": "",
        "logged": logged,
        "available": available,
        "playable": ext in BROWSER_PLAYABLE_EXTS,
    }


def _is_publish_name(folder_name: str, file_name: str) -> bool:
    stem = Path(file_name).stem
    if folder_name == LAST_LABEL:
        return bool(PUBLISH_LAST_STEM.match(stem))
    match = PUBLISH_VERSION_STEM.match(stem)
    return bool(VERSION_DIR.match(folder_name) and match and f"v{match.group('num')}" == folder_name)


def _subdirs(folder: Path) -> list[Path]:
    try:
        return sorted(path for path in folder.iterdir() if path.is_dir())
    except OSError:
        return []


def _last_dirs(root: Path) -> list[Path]:
    """The last/ folders below a step or task folder ({task}/{variant}/last or {variant}/last)."""
    found: list[Path] = []
    stack = [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        for child in _subdirs(folder):
            if child.name == REF_DIR or VERSION_DIR.match(child.name):
                continue
            if child.name == LAST_LABEL:
                found.append(child)
            elif depth < LAST_DIR_DEPTH:
                stack.append((child, depth + 1))
    return found


def _newest_last_file(root: Path) -> Path | None:
    best: Path | None = None
    best_mtime = -1.0
    for folder in _last_dirs(root):
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for path in entries:
            if not path.is_file() or path.suffix.lower() not in ALLOWED_EXTS or not PUBLISH_LAST_STEM.match(path.stem):
                continue
            mtime = path.stat().st_mtime
            if mtime > best_mtime:
                best, best_mtime = path, mtime
    return best


def _published_versions(variant: Path, prefix: str, ext: str) -> dict[int, str]:
    """{version number: "vNNN/<file>"} of the published versions of *prefix* in a variant folder."""
    by_number: dict[int, str] = {}
    for version_dir in _subdirs(variant):
        if not VERSION_DIR.match(version_dir.name):
            continue
        for path in version_dir.iterdir():
            match = PUBLISH_VERSION_STEM.match(path.stem)
            if path.is_file() and match and match.group("prefix") == prefix and path.suffix.lower() == ext:
                by_number.setdefault(int(match.group("num")), f"{version_dir.name}/{path.name}")
    return by_number

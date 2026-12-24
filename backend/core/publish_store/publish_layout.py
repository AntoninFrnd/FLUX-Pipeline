# publish_layout.py - publish layout of one variant folder.
#
# <dest> is the {variant} folder of the project template (flux_naming.layout.variant_dir):
#   <dest>/vNNN/<base>_vNNN.ext        immutable version, written first (never overwritten)
#   <dest>/vNNN/<frames>               a frame sequence or a multi-file version (layered USD)
#   <dest>/live/<base>_live.ext        LIVE derived from it: USD pointer layer, or copy + .flux.json
#   <dest>/live/<base>_live.ext.link   LIVE as a JSON pointer (heavy files, sequences)
# See live_pointer.py for the three LIVE forms and their classification.
#
# One <dest> holds one base (project_type_name_step_task_variant). Each extension keeps its own
# vNNN lineage, so a publish of .ma + .abc lands both in the same vNNN/ folder. Older layouts are
# not read (no back-compat).

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Generator
from contextlib import suppress
from pathlib import Path
from typing import Any

from flux_naming.naming import format_version, get_base_name, is_version_label, parse_version
from flux_runtime.logs import get_logger

from core.constants import DEFAULT_PADDING, LIVE_LABEL
from core.paths import ensure_dir
from core.publish_store import live_pointer as lp
from core.publish_store import live_texture

log = get_logger(__name__)

_VERSION_DIR_RE = re.compile(r"^v(\d+)$")


# ── folders ─────────────────────────────────────────────────────────────────────


def version_dirs(dest_folder: Path) -> list[tuple[int, Path]]:
    """(N, <dest>/vNNN) for every version folder, ascending."""
    versions: list[tuple[int, Path]] = []
    if not dest_folder.is_dir():
        return versions
    for folder in dest_folder.iterdir():
        match = _VERSION_DIR_RE.match(folder.name)
        if match and folder.is_dir():
            versions.append((int(match.group(1)), folder))
    return sorted(versions)


def holds_publish(project_path: Path, rel: str) -> bool:
    """True when <project>/<rel> is a published file or folder, or holds one (a file below a vNNN/ or live/).

    Its name and place are written in the scenes and the USD files that use it: it is not renamed nor moved.
    """
    if any(is_version_label(part) for part in Path(rel).parts[:-1]):
        return True

    for folder, _subfolders, files in os.walk(project_path / rel):
        inside = Path(folder).relative_to(project_path)
        if files and any(is_version_label(part) for part in inside.parts):
            return True
    return False


def live_dir(dest_folder: Path) -> Path:
    """The live/ folder of a variant folder."""
    return lp.live_dir(dest_folder)


def flat_version_path(dest_folder: Path, base: str, ver: int, ext: str, padding: int = DEFAULT_PADDING) -> Path:
    """Version file: <dest>/vNNN/<base>_vNNN.ext."""
    return lp.version_file(dest_folder, base, ver, ext, padding)


def sequence_folder(dest_folder: Path, base: str, ver: int, padding: int = DEFAULT_PADDING) -> Path:
    """Folder of a multi-file version (frame sequence, layered USD): <dest>/vNNN/.

    *base* is kept in the signature for the callers; a <dest> holds a single base.
    """
    return dest_folder / format_version(ver, padding)


def highest_flat_version(dest_folder: Path, base: str, ext: str | None = None) -> int:
    """Highest N whose vNNN/<base>_vNNN.ext exists (any extension when *ext* is None).

    An image and a .tx published alone share their numbers: the .tx made from the image goes beside it.
    """
    exts = live_texture.numbered_with(ext) if ext else None
    highest = 0
    for ver, folder in version_dirs(dest_folder):
        for path in folder.glob(f"{base}_{folder.name}.*"):
            if not path.is_file():
                continue
            if exts is None or lp.full_ext(path.name).lower() in exts:
                highest = max(highest, ver)
    return highest


def highest_sequence_version(dest_folder: Path, base: str, ext: str | None = None) -> int:
    """Highest vNNN/ folder (empty ones count) holding files of *ext* when given."""
    highest = 0
    for ver, folder in version_dirs(dest_folder):
        holds_files = any(path.is_file() for path in folder.iterdir())
        if ext is not None and holds_files and not _has_ext(folder, ext):
            continue
        highest = max(highest, ver)
    return highest


def highest_version_any(folder: Path, base: str) -> int:
    """Highest version number of *base* across all formats (0 when none)."""
    return max(highest_flat_version(folder, base), highest_sequence_version(folder, base))


def _has_ext(folder: Path, ext: str) -> bool:
    """True when vNNN/ holds a file of *ext*, or is reserved for one."""
    for path in _written_files(folder):
        if path.name.lower().endswith(ext.lower()):
            return True
    return lp.is_unfinished(folder, ext)


def _written_files(folder: Path) -> list[Path]:
    """The files of a vNNN/, in-flight temp files aside."""
    files: list[Path] = []
    for path in folder.iterdir():
        if path.is_file() and not lp.is_temp_name(path.name):
            files.append(path)
    return files


# ── writers ─────────────────────────────────────────────────────────────────────


def publish_into_layout(
    source_path: Path,
    dest_folder: Path,
    base_name: str,
    *,
    padding: int = DEFAULT_PADDING,
    user: str = "",
    settings: dict[str, Any] | None = None,
    element: str = "",
) -> tuple[Path, int]:
    """Publish *source_path* (a single file) into *dest_folder*.

    With *element* it is about one element of a shot: vNNN/<base>_vNNN_<element>.ext, with a LIVE of its own.
    The elements of a task share its numbers, so that a version tells one moment of the task.

    1. The source is written as an immutable vNNN/<base>_vNNN.ext (temp + rename).
    2. LIVE is derived in live/: USD pointer layer, copy + .flux.json, or .link.
    Returns (active_path, version): the LIVE file, or the version file when LIVE is a
    .link or could not be updated (locked). Raises OSError when the version write fails.
    """
    ext = lp.full_ext(source_path.name)
    ensure_dir(dest_folder)
    if settings is None:
        settings = lp.load_storage_settings(dest_folder)

    if element:
        versions = [number for number, _folder in version_dirs(dest_folder)]
        first = max(versions, default=0) + 1
        ending = f"_{element}{ext}"
    else:
        first = highest_flat_version(dest_folder, base_name, ext) + 1
        ending = ext
    version_path, ver = lp.write_version(source_path, dest_folder, base_name, ending, first, padding)

    mode = lp.classify(ext, lp.path_size(version_path), settings=settings)
    live = lp.write_live(dest_folder, base_name, ending, version_path, ver, mode, user=user, padding=padding)
    if live is None or live.name.endswith(lp.LINK_SUFFIX):
        return version_path, ver
    return live, ver


def reserve_version(dest_folder: Path, base: str, ext: str, *, padding: int = DEFAULT_PADDING) -> int:
    """Version number for a writer that renders straight to disk (ROP, script save).

    Returns the first N whose vNNN/<base>_vNNN.ext and vNNN/ frames of *ext* are both free,
    and creates vNNN/. The writer targets that folder, then calls finalize_rendered_version, or
    discard_rendered_version: until then nobody takes the version for a finished one.
    """
    ensure_dir(dest_folder)
    highest_flat = highest_flat_version(dest_folder, base, ext)
    highest_sequence = highest_sequence_version(dest_folder, base, ext)
    ver = max(highest_flat, highest_sequence) + 1
    while True:
        folder = ensure_dir(sequence_folder(dest_folder, base, ver, padding))
        if not _has_ext(folder, ext) and lp.start_version(folder, ext):
            return ver
        ver += 1


def reserve_layered_version(dest_folder: Path, base: str, *, padding: int = DEFAULT_PADDING) -> int:
    """Version number for a layered USD publish, and creates its vNNN/ folder.

    Unlike reserve_version, the number is not per format: a layered root is
    ``vNNN/<base>.usd*`` (no version slot), so a folder that holds anything is taken
    (a .usda publish after a .usd one must not land in the same vNNN/).
    """
    ensure_dir(dest_folder)
    ver = highest_sequence_version(dest_folder, base) + 1
    while not lp.start_version(ensure_dir(sequence_folder(dest_folder, base, ver, padding)), lp.LAYERED):
        ver += 1
    return ver


def finalize_rendered_version(
    dest_folder: Path,
    base: str,
    ext: str,
    ver: int,
    *,
    is_sequence: bool = False,
    pattern: str | None = None,
    user: str = "",
    padding: int = DEFAULT_PADDING,
) -> Path | None:
    """Derive LIVE once a writer has rendered version *ver* in place.

    Single file: vNNN/<base>_vNNN.ext ; sequence: vNNN/ with *pattern* as the frame file
    name. Returns the active path (LIVE, or the version when LIVE is a .link or locked), or
    None when the version is missing on disk (failed cook).
    """
    if is_sequence:
        version_path = sequence_folder(dest_folder, base, ver, padding)
    else:
        version_path = flat_version_path(dest_folder, base, ver, ext, padding)
    if not version_path.exists() or (is_sequence and not _written_files(version_path)):
        log.warning("Rendered version missing, LIVE not updated: %s", version_path)
        return None

    settings = lp.load_storage_settings(dest_folder)
    mode = lp.classify(ext, lp.path_size(version_path), is_sequence=is_sequence, settings=settings)
    live = lp.write_live(dest_folder, base, ext, version_path, ver, mode, user=user, padding=padding, pattern=pattern)
    if live is None or live.name.endswith(lp.LINK_SUFFIX):
        return version_path
    return live


def discard_rendered_version(
    dest_folder: Path, base: str, ext: str, ver: int, *, is_sequence: bool = False, padding: int = DEFAULT_PADDING
) -> None:
    """Remove the partial output of a failed writer for a reserved version.

    The other formats published in the same vNNN/ stay. What a software still holds stays on disk, and stays marked as
    not finished.
    """
    folder = sequence_folder(dest_folder, base, ver, padding)
    if is_sequence and lp.is_unfinished(folder, lp.LAYERED):
        _discard_layered_version(folder, ext)
    else:
        failed = _files_of(folder, ext) if is_sequence else [flat_version_path(dest_folder, base, ver, ext, padding)]
        try:
            for path in failed:
                path.unlink(missing_ok=True)
            lp.finish_version(folder, ext)
        except OSError as exc:
            log.warning("Could not remove failed output %s: %s", folder, exc)

    # A failed first publish must not leave empty vNNN/ or variant folders behind:
    # rmdir only succeeds on an empty folder.
    for empty in (folder, dest_folder):
        with suppress(OSError):
            if empty.is_dir() and not any(empty.iterdir()):
                empty.rmdir()


def _discard_layered_version(folder: Path, ext: str) -> None:
    """A USD in several layers has its vNNN/ for itself, textures included."""
    shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():
        lp.start_version(folder, ext)


def _files_of(folder: Path, ext: str) -> list[Path]:
    found: list[Path] = []
    for path in folder.rglob("*"):
        if path.name.lower().endswith(ext.lower()):
            found.append(path)
    return sorted(found)


def rendered_problem(dest_folder: Path, base: str, ext: str, ver: int, *, is_sequence: bool = False) -> str:
    """Why the version a writer has just rendered is not a publish, for the artist; empty when it is.

    A software can answer "done" after writing nothing, or an empty file: that version is removed here.
    """
    version_path = flat_version_path(dest_folder, base, ver, ext)
    folder = version_path.parent
    rendered = _written_files(folder) if folder.is_dir() else []
    if not is_sequence:
        rendered = [path for path in rendered if path == version_path]
    problem = "" if rendered else "Le logiciel n'a écrit aucun fichier : rien n'est publié."
    for path in rendered:
        if path.stat().st_size == 0:
            problem = f"Le logiciel a écrit un fichier vide ({path.name}) : rien n'est publié."

    if problem:
        discard_rendered_version(dest_folder, base, ext, ver, is_sequence=is_sequence)
    return problem


def last_problem(dest_folder: Path, base: str, ext: str, ver: int) -> str:
    """Why LIVE does not give version *ver* after its publish, for the artist; empty when it does, or is locked."""
    if lp.read_lock(dest_folder) is not None:
        return ""
    info = lp.read_live(dest_folder, base, ext)
    if info is not None:
        # A version that cannot be read is not a proof, and a newer one is a colleague's publish.
        live_version = parse_version(info["version"] or "")
        if live_version is None or live_version >= ver:
            return ""
    return (
        f"{format_version(ver)} est écrite, mais live n'a pas suivi : le fichier live est ouvert dans un logiciel. "
        "Ferme-le puis republie."
    )


def next_publish_version(dest_folder: Path, base: str, ext: str) -> int:
    """Version number the next publish of *ext* will take (preflight label)."""
    ext = ext if ext.startswith(".") else f".{ext}"
    return highest_flat_version(dest_folder, base, ext) + 1


# ── readers ─────────────────────────────────────────────────────────────────────


def is_listed(name: str) -> bool:
    """False for LIVE sidecars and in-flight temp files."""
    return not lp.is_temp_name(name) and lp.parse_published_name(name)[2] != "meta"


def _base_of(name: str) -> str:
    stem, ext, _role = lp.parse_published_name(name)
    return get_base_name(f"{stem}{ext}" if ext else stem)


def published_files(folder: Path, base: str | None = None) -> Generator[Path, None, None]:
    """Yield the published data files of *folder*: live/ entries, then each vNNN/ file.

    With *base*, only the files of that base. Frames of a sequence are yielded too.
    """
    live = live_dir(folder)
    if live.is_dir():
        for path in sorted(live.iterdir()):
            if path.is_file() and is_listed(path.name) and (base is None or _base_of(path.name) == base):
                yield path
    for _, version_folder in version_dirs(folder):
        for path in sorted(version_folder.iterdir()):
            if path.is_file() and is_listed(path.name) and (base is None or path.name.startswith(f"{base}_")):
                yield path


def live_extensions(folder: Path, base: str) -> list[str]:
    """Extensions that have a LIVE (file or .link) for *base*, sorted."""
    stem = f"{base}_{LIVE_LABEL}"
    extensions: set[str] = set()
    live = live_dir(folder)
    if live.is_dir():
        for path in live.glob(f"{stem}.*"):
            if not path.is_file() or lp.is_temp_name(path.name):
                continue
            path_stem, ext, role = lp.parse_published_name(path.name)
            if role != "meta" and path_stem == stem and ext:
                extensions.add(ext)
    return sorted(extensions, key=str.lower)


def live_version_label(folder: Path, base: str, ext: str) -> str | None:
    """vNNN recorded in the LIVE metadata of *ext*, None when missing."""
    info = lp.read_live(folder, base, ext if ext.startswith(".") else f".{ext}")
    return info["version"] if info else None


def find_live_file(folder: Path, base: str, fmt: str | None = None) -> Path | None:
    """The file (or sequence folder) to load for the LIVE of *base*.

    live/<base>_live.ext (pointer layer or copy) or the target of live/<base>_live.ext.link.
    With *fmt*, only that format; otherwise the first format found wins.
    """
    extensions = [f".{fmt.lstrip('.').lower()}"] if fmt else live_extensions(folder, base)
    for ext in extensions:
        info = lp.read_live(folder, base, ext)
        if info is not None:
            return info["target"]
    return None


def find_version_file(folder: Path, base: str, version: str, fmt: str | None = None) -> Path | None:
    """The file of a given vNNN (first format found, or *fmt*)."""
    version = version.lower()
    version_folder = folder / version
    if not version_folder.is_dir():
        return None
    pattern = f"{base}_{version}.{fmt.lstrip('.').lower()}" if fmt else f"{base}_{version}.*"
    for path in sorted(version_folder.glob(pattern)):
        if path.is_file() and is_listed(path.name):
            return path
    return None

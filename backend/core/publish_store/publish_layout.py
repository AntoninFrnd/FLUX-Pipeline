# publish_layout.py - publish layout of one variant folder.
#
# <dest> is the {variant} folder of the project template (flux_naming.layout.variant_dir):
#   <dest>/vNNN/<base>_vNNN.ext        immutable version, written first (never overwritten)
#   <dest>/vNNN/<frames>               a frame sequence or a multi-file version (layered USD)
#   <dest>/last/<base>_last.ext        LAST derived from it: USD pointer layer, or copy + .flux.json
#   <dest>/last/<base>_last.ext.link   LAST as a JSON pointer (heavy files, sequences)
# See last_pointer.py for the three LAST forms and their classification.
#
# One <dest> holds one base (project_type_name_step_task_variant). Each extension keeps its own
# vNNN lineage, so a publish of .ma + .abc lands both in the same vNNN/ folder. Older layouts are
# not read (no back-compat).

# last_pointer returns untyped dicts until the USD work rewrites it.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false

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

from core.constants import DEFAULT_PADDING, LAST_LABEL
from core.paths import ensure_dir
from core.publish_store import last_pointer as lp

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
    """True when <project>/<rel> is a published file or folder, or holds one (a file below a vNNN/ or last/).

    Its name and place are written in the scenes and the USD files that use it: it is not renamed nor moved.
    """
    if any(is_version_label(part) for part in Path(rel).parts[:-1]):
        return True

    for folder, _subfolders, files in os.walk(project_path / rel):
        inside = Path(folder).relative_to(project_path)
        if files and any(is_version_label(part) for part in inside.parts):
            return True
    return False


def last_dir(dest_folder: Path) -> Path:
    """The last/ folder of a variant folder."""
    return lp.last_dir(dest_folder)


def flat_version_path(dest_folder: Path, base: str, ver: int, ext: str, padding: int = DEFAULT_PADDING) -> Path:
    """Version file: <dest>/vNNN/<base>_vNNN.ext."""
    return lp.version_file(dest_folder, base, ver, ext, padding)


def sequence_folder(dest_folder: Path, base: str, ver: int, padding: int = DEFAULT_PADDING) -> Path:
    """Folder of a multi-file version (frame sequence, layered USD): <dest>/vNNN/.

    *base* is kept in the signature for the callers; a <dest> holds a single base.
    """
    return dest_folder / format_version(ver, padding)


def highest_flat_version(dest_folder: Path, base: str, ext: str | None = None) -> int:
    """Highest N whose vNNN/<base>_vNNN.ext exists (any extension when *ext* is None)."""
    highest = 0
    for ver, folder in version_dirs(dest_folder):
        for path in folder.glob(f"{base}_{folder.name}.*"):
            if not path.is_file():
                continue
            if ext is None or lp.full_ext(path.name).lower() == ext.lower():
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
    """True when vNNN/ holds a file of *ext*, in-flight temp files aside."""
    for path in folder.iterdir():
        if not path.is_file() or lp.is_temp_name(path.name):
            continue
        if path.name.lower().endswith(ext.lower()):
            return True
    return False


# ── writers ─────────────────────────────────────────────────────────────────────


def publish_into_layout(
    source_path: Path,
    dest_folder: Path,
    base_name: str,
    *,
    padding: int = DEFAULT_PADDING,
    user: str = "",
    settings: dict[str, Any] | None = None,
) -> tuple[Path, int]:
    """Publish *source_path* (a single file) into *dest_folder*.

    1. The source is written as an immutable vNNN/<base>_vNNN.ext (temp + rename).
    2. LAST is derived in last/: USD pointer layer, copy + .flux.json, or .link.
    Returns (active_path, version): the LAST file, or the version file when LAST is a
    .link or could not be updated (locked). Raises OSError when the version write fails.
    """
    ext = lp.full_ext(source_path.name)
    ensure_dir(dest_folder)
    if settings is None:
        settings = lp.load_storage_settings(dest_folder)

    first = highest_flat_version(dest_folder, base_name, ext) + 1
    version_path, ver = lp.write_version(source_path, dest_folder, base_name, ext, first, padding)

    mode = lp.classify(ext, lp.path_size(version_path), settings=settings)
    last = lp.write_last(dest_folder, base_name, ext, version_path, ver, mode, user=user, padding=padding)
    if last is None or mode == lp.MODE_LINK:
        return version_path, ver
    return last, ver


def reserve_version(dest_folder: Path, base: str, ext: str, *, padding: int = DEFAULT_PADDING) -> int:
    """Version number for a writer that renders straight to disk (ROP, script save).

    Returns the first N whose vNNN/<base>_vNNN.ext and vNNN/ frames of *ext* are both free,
    and creates vNNN/. The writer targets that folder, then calls finalize_rendered_version.
    """
    ensure_dir(dest_folder)
    highest_flat = highest_flat_version(dest_folder, base, ext)
    highest_sequence = highest_sequence_version(dest_folder, base, ext)
    ver = max(highest_flat, highest_sequence) + 1
    while True:
        folder = sequence_folder(dest_folder, base, ver, padding)
        file_taken = flat_version_path(dest_folder, base, ver, ext, padding).exists()
        if not file_taken and not (folder.is_dir() and _has_ext(folder, ext)):
            break
        ver += 1
    ensure_dir(sequence_folder(dest_folder, base, ver, padding))
    return ver


def reserve_layered_version(dest_folder: Path, base: str, *, padding: int = DEFAULT_PADDING) -> int:
    """Version number for a layered USD publish, and creates its vNNN/ folder.

    Unlike reserve_version, the number is not per format: a layered root is
    ``vNNN/<base>.usd*`` (no version slot), so a folder that holds anything is taken
    (a .usda publish after a .usd one must not land in the same vNNN/).
    """
    ensure_dir(dest_folder)
    ver = highest_sequence_version(dest_folder, base) + 1
    ensure_dir(sequence_folder(dest_folder, base, ver, padding))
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
    """Derive LAST once a writer has rendered version *ver* in place.

    Single file: vNNN/<base>_vNNN.ext ; sequence: vNNN/ with *pattern* as the frame file
    name. Returns the active path (LAST, or the version when LAST is a .link or locked), or
    None when the version is missing on disk (failed cook).
    """
    if is_sequence:
        version_path = sequence_folder(dest_folder, base, ver, padding)
    else:
        version_path = flat_version_path(dest_folder, base, ver, ext, padding)
    if not version_path.exists() or (is_sequence and not any(version_path.iterdir())):
        log.warning("Rendered version missing, LAST not updated: %s", version_path)
        return None

    settings = lp.load_storage_settings(dest_folder)
    mode = lp.classify(ext, lp.path_size(version_path), is_sequence=is_sequence, settings=settings)
    last = lp.write_last(dest_folder, base, ext, version_path, ver, mode, user=user, padding=padding, pattern=pattern)
    if last is None or mode == lp.MODE_LINK:
        return version_path
    return last


def discard_rendered_version(
    dest_folder: Path, base: str, ext: str, ver: int, *, is_sequence: bool = False, padding: int = DEFAULT_PADDING
) -> None:
    """Remove the partial output of a failed writer for a reserved version."""
    folder = sequence_folder(dest_folder, base, ver, padding)
    target = folder if is_sequence else flat_version_path(dest_folder, base, ver, ext, padding)
    try:
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.exists():
            target.unlink()
    except OSError as exc:
        log.warning("Could not remove failed output %s: %s", target, exc)

    # A failed first publish must not leave empty vNNN/ or variant folders behind:
    # rmdir only succeeds on an empty folder.
    for empty in (folder, dest_folder):
        with suppress(OSError):
            if empty.is_dir() and not any(empty.iterdir()):
                empty.rmdir()


def rendered_problem(dest_folder: Path, base: str, ext: str, ver: int, *, is_sequence: bool = False) -> str:
    """Why the version a writer has just rendered is not a publish, for the artist; empty when it is.

    A software can answer "done" after writing nothing, or an empty file: that version is removed here.
    """
    version_path = flat_version_path(dest_folder, base, ver, ext)
    rendered = list(version_path.parent.glob("*" if is_sequence else version_path.name))
    problem = "" if rendered else "Le logiciel n'a écrit aucun fichier : rien n'est publié."
    for path in rendered:
        if path.is_file() and path.stat().st_size == 0:
            problem = f"Le logiciel a écrit un fichier vide ({path.name}) : rien n'est publié."

    if problem:
        discard_rendered_version(dest_folder, base, ext, ver, is_sequence=is_sequence)
    return problem


def last_problem(dest_folder: Path, base: str, ext: str, ver: int) -> str:
    """Why LAST does not give version *ver* after its publish, for the artist; empty when it does."""
    info: dict[str, Any] | None = lp.read_last(dest_folder, base, ext)
    if info is not None:
        # A version that cannot be read is not a proof, and a newer one is a colleague's publish.
        last_version = parse_version(info["version"] or "")
        if last_version is None or last_version >= ver:
            return ""
    return (
        f"{format_version(ver)} est écrite, mais last n'a pas suivi : le fichier last est ouvert dans un logiciel. "
        "Ferme-le puis republie."
    )


def next_publish_version(dest_folder: Path, base: str, ext: str) -> int:
    """Version number the next publish of *ext* will take (preflight label)."""
    ext = ext if ext.startswith(".") else f".{ext}"
    return highest_flat_version(dest_folder, base, ext) + 1


# ── readers ─────────────────────────────────────────────────────────────────────


def is_listed(name: str) -> bool:
    """False for LAST sidecars and in-flight temp files."""
    return not lp.is_temp_name(name) and lp.parse_published_name(name)[2] != "meta"


def _base_of(name: str) -> str:
    stem, ext, _role = lp.parse_published_name(name)
    return get_base_name(f"{stem}{ext}" if ext else stem)


def published_files(folder: Path, base: str | None = None) -> Generator[Path, None, None]:
    """Yield the published data files of *folder*: last/ entries, then each vNNN/ file.

    With *base*, only the files of that base. Frames of a sequence are yielded too.
    """
    last = last_dir(folder)
    if last.is_dir():
        for path in sorted(last.iterdir()):
            if path.is_file() and is_listed(path.name) and (base is None or _base_of(path.name) == base):
                yield path
    for _, version_folder in version_dirs(folder):
        for path in sorted(version_folder.iterdir()):
            if path.is_file() and is_listed(path.name) and (base is None or path.name.startswith(f"{base}_")):
                yield path


def last_extensions(folder: Path, base: str) -> list[str]:
    """Extensions that have a LAST (file or .link) for *base*, sorted."""
    stem = f"{base}_{LAST_LABEL}"
    extensions: set[str] = set()
    last = last_dir(folder)
    if last.is_dir():
        for path in last.glob(f"{stem}.*"):
            if not path.is_file() or lp.is_temp_name(path.name):
                continue
            path_stem, ext, role = lp.parse_published_name(path.name)
            if role != "meta" and path_stem == stem and ext:
                extensions.add(ext)
    return sorted(extensions, key=str.lower)


def last_version_label(folder: Path, base: str, ext: str) -> str | None:
    """vNNN recorded in the LAST metadata of *ext*, None when missing."""
    info = lp.read_last(folder, base, ext if ext.startswith(".") else f".{ext}")
    return info["version"] if info else None


def find_last_file(folder: Path, base: str, fmt: str | None = None) -> Path | None:
    """The file (or sequence folder) to load for the LAST of *base*.

    last/<base>_last.ext (pointer layer or copy) or the target of last/<base>_last.ext.link.
    With *fmt*, only that format; otherwise the first format found wins.
    """
    extensions = [f".{fmt.lstrip('.').lower()}"] if fmt else last_extensions(folder, base)
    for ext in extensions:
        info = lp.read_last(folder, base, ext)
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

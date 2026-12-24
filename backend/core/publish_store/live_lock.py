# live_lock.py: hold the LIVE of a task on a chosen version, or let it follow the publishes again.
#
# A task is published in several files (usd, abc, fbx, or one per animated element) that must show the same work: they
# are locked, moved and unlocked together. A file that the chosen version does not hold goes to its newest version
# before it: what the task was when that version came out. The .tx made from a texture goes with it (live_texture.py).

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from flux_naming.naming import is_version_label, parse_version

from core.constants import LIVE_LABEL
from core.publish_store import live_pointer as lp
from core.publish_store import live_texture
from core.publish_store.publish_layout import version_dirs

# What follows <base>_vNNN in a version folder: an element, a frame number, an extension.
_AFTER_VERSION = re.compile(
    r"(?P<element>_[A-Za-z0-9]+)?(?P<frame>\.\d+)?(?P<ext>\.bgeo\.sc|\.bgeo\.gz|\.geo\.sc|\.geo\.gz|\.[^.]+)"
)

# {extension: {version number: its file}}
Published = dict[str, dict[int, lp.VersionFile]]


class MissingFormatsError(ValueError):
    """The chosen version does not hold every format of the task."""

    def __init__(self, version: str, formats: list[str]) -> None:
        super().__init__(f"{version} n'a pas : {', '.join(formats)}")
        self.formats = formats


@dataclass(frozen=True)
class LiveState:
    """The live version of a task. *formats* are "usd", or "hero01.usd" for one element."""

    version: str | None
    newest: str
    lock: lp.LiveLock | None
    formats: list[str]


def read_state(dest: Path, base: str) -> LiveState | None:
    """The live version of a publish folder, None when nothing is published in it."""
    published = _published(dest, base)
    if not published:
        return None

    lock = lp.read_lock(dest)
    return LiveState(
        version=lock.version if lock else _highest_live(dest, base, published),
        newest=_newest_label(published),
        lock=lock,
        formats=_format_names(published),
    )


def lock_live(dest: Path, base: str, version: str, *, by: str, reason: str, accept_missing: bool = False) -> None:
    """Put every format of the task on *version* and keep it there until `unlock_live`.

    Raises ValueError without a reason or for an unknown version, MissingFormatsError unless *accept_missing*, and
    OSError when a LIVE is held by a software: nothing has moved then.
    """
    reason = " ".join(reason.split())
    if not reason:
        raise ValueError("Une raison est demandée pour bloquer la version live")

    published = _published(dest, base)
    number = parse_version(version.strip().lower()) or 0
    holding = [ext for ext, versions in published.items() if number in versions]
    if not holding:
        raise ValueError(_why_not_there(dest, number, version))
    missing = {ext: versions for ext, versions in published.items() if number not in versions}
    label = published[holding[0]][number].version
    if missing and not accept_missing:
        raise MissingFormatsError(label, _format_names(missing))

    lock = lp.LiveLock(label, by, lp.utc_now(), reason)
    lp.move_lives(dest, base, lambda: _versions_at(dest, base, number), lock, by)


def unlock_live(dest: Path, base: str, *, by: str) -> None:
    """Put every format back on its newest version, and follow the publishes again. Raises OSError like `lock_live`."""
    if lp.read_lock(dest) is None:
        return
    lp.move_lives(dest, base, lambda: _newest_versions(dest, base), None, by)


def lock_over(published: Path) -> lp.LiveLock | None:
    """The lock that kept LIVE away from the version just *published*, None when LIVE moved.

    *published* is what a publish answers: the LIVE it moved, else the version (a file, a frame pattern, a folder of
    tiles). The version of the answer is the one LIVE stays on for this format: each format has its own number.
    """
    for folder in (published, published.parent):
        if is_version_label(folder.name) and folder.name != LIVE_LABEL:
            return _lock_over_version(published, folder)
    return None


def _lock_over_version(published: Path, folder: Path) -> lp.LiveLock | None:
    dest = folder.parent
    lock = lp.read_lock(dest)
    if lock is None:
        return None

    name = published.name
    if published == folder:
        name = min((path.name for path in folder.iterdir()), default="")
    base, ext = _split_name(name, folder.name)
    live = lp.read_live(dest, base, ext)
    kept_on = live["version"] if live else None
    if kept_on == folder.name:
        return None
    return replace(lock, version=kept_on or lock.version)


def _split_name(name: str, label: str) -> tuple[str, str]:
    """(base, extension) of a file or frame pattern of the version *label*; the element goes with the extension."""
    base, version, after = name.partition(f"_{label}")
    if not version:  # the root of a layered USD
        return Path(name).stem, Path(name).suffix
    known = _AFTER_VERSION.fullmatch(after)
    if known is None:
        return base, lp.full_ext(after)
    return base, (known["element"] or "") + known["ext"]


# ── Versions on disk ───────────────────────────────────────────────────────────


def _published(dest: Path, base: str) -> Published:
    """Every finished version of every format, by reading the names in the vNNN/ folders."""
    found: Published = {}
    for number, folder in version_dirs(dest):
        files = _version_files(folder, base)
        for ext, version in files.items():
            if not live_texture.is_derived(ext, files) and not lp.is_unfinished(folder, ext):
                found.setdefault(ext, {})[number] = version
    return found


def _version_files(folder: Path, base: str) -> dict[str, lp.VersionFile]:
    """The file of each extension in one vNNN/ folder, finished or not."""
    files: dict[str, lp.VersionFile] = {}
    for path in folder.iterdir():
        version = _version_file(path, base)
        if version is not None:
            files[version.ext] = version
    return files


def _why_not_there(dest: Path, number: int, asked: str) -> str:
    for candidate, folder in version_dirs(dest):
        if candidate == number and any(folder.glob(f"{lp.WRITING_NAME}*")):
            return f"{folder.name} n'est pas terminée : un logiciel l'écrit, ou s'est arrêté avant la fin"
    return f"Version inconnue : {asked}"


def _version_file(path: Path, base: str) -> lp.VersionFile | None:
    """What *path*, a file of a vNNN/ folder, is the version of; None for a file that goes with it (proxy, texture)."""
    folder = path.parent
    extension = path.suffix
    if path.name == f"{base}{extension}" and extension.lower() in lp.LAYER_EXTS:
        return lp.VersionFile(extension, folder.name, path)  # the root of a layered USD has no version in its name

    prefix = f"{base}_{folder.name}"
    after = _AFTER_VERSION.fullmatch(path.name[len(prefix) :]) if path.name.startswith(prefix) else None
    if after is None:
        return None
    ext = (after["element"] or "") + after["ext"]
    return lp.VersionFile(ext, folder.name, folder if after["frame"] else path)


def _versions_at(dest: Path, base: str, number: int) -> list[lp.VersionFile]:
    """The files of version *number*; for a format it lacks, the newest before it, else the one that is live now."""
    published = _published(dest, base)
    chosen: list[lp.VersionFile] = []
    for ext, versions in published.items():
        earlier = [candidate for candidate in versions if candidate <= number]
        kept = max(earlier) if earlier else _live_number(dest, base, ext)
        if kept in versions:
            chosen.append(versions[kept])
    return _with_tx(dest, base, chosen, published)


def _newest_versions(dest: Path, base: str) -> list[lp.VersionFile]:
    published = _published(dest, base)
    newest = [versions[max(versions)] for versions in published.values()]
    return _with_tx(dest, base, newest, published)


def _with_tx(dest: Path, base: str, chosen: list[lp.VersionFile], published: Published) -> list[lp.VersionFile]:
    derived = [tx for tx in live_texture.tx_of(dest, base, chosen) if tx.ext not in published]
    return chosen + derived


def _live_number(dest: Path, base: str, ext: str) -> int:
    live = lp.read_live(dest, base, ext)
    return parse_version(live["version"] or "") or 0 if live else 0


def _highest_live(dest: Path, base: str, published: Published) -> str | None:
    """The version of the most advanced LIVE, None when none can be read."""
    live = {_live_number(dest, base, ext): ext for ext in published}
    number = max(live)
    version = published[live[number]].get(number)
    return version.version if version else None


def _newest_label(published: Published) -> str:
    newest: dict[int, str] = {}
    for versions in published.values():
        number = max(versions)
        newest[number] = versions[number].version
    return newest[max(newest)]


def _format_names(published: Published) -> list[str]:
    return sorted(ext.lstrip("._") for ext in published)

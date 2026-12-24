"""DestinationPreview: where a publish will land, read-only (the publisher's Destination card, ADR 0017).

The token-resolved folder, the vNNN the next publish writes, and what already sits there, most telling first:
the previous version of this format, the LIVE of the other formats, then the newest of the rest.
"""

from __future__ import annotations

from pathlib import Path

from flux_naming.constants import LIVE_LABEL
from flux_naming.naming import format_version

from flux_publisher.core.ports import PublishStore

# Existing entries shown by name; the rest is only counted.
MAX_SHOWN = 4


class DestinationPreview:
    """Reads the publish layout of *store*; never writes."""

    def __init__(self, store: PublishStore) -> None:
        self._store = store

    def destination_preview(
        self,
        project_path: Path,
        base: str,
        ext: str,
        sequence: bool = False,
        layered: bool = False,
        rendered: bool = False,
    ) -> dict[str, object] | None:
        """The Destination card of *base* + *ext*, None when its folder does not resolve.

        *rendered*: a software writes the file in place, so any vNNN/ already holding this format
        (frames, or nothing yet) is taken.
        *layered*: a USD publish made of several layers, written as vNNN/<base>.usd.
        """
        ext = ext if ext.startswith(".") else f".{ext}"
        dest = self._store.resolve_folder(project_path, f"{base}_{LIVE_LABEL}{ext}")
        if dest is None:
            return None

        label = format_version(self._next_version(dest, base, ext, sequence or rendered, layered))
        entries = self._entries(dest)
        live_name = f"{LIVE_LABEL}/{base}_{LIVE_LABEL}{ext}"
        picked = self._most_telling(dest, base, ext, sequence, layered, entries)

        # What this publish writes is not "existing"; the rest fills the card, newest versions first.
        written = {f"{label}/{base}_{label}{ext}", f"{label}/", live_name}
        rest: list[str] = []
        for name in entries:
            if name not in picked and name not in written:
                rest.append(name)
        rest.sort(key=str.lower, reverse=True)
        while rest and len(picked) < MAX_SHOWN:
            picked.append(rest.pop(0))

        live_prefix = f"{LIVE_LABEL}/{base}_{LIVE_LABEL}"
        # The vNNN each shown LIVE points to makes the lineage of each format readable.
        existing_versions: dict[str, str | None] = {}
        for name in picked:
            if name.startswith(live_prefix + "."):
                extension = name[len(live_prefix) :]
                existing_versions[name] = self._store.live_version_label(dest, base, extension)
        return {
            "abs_path": str(dest),
            "rel_path": _relative(dest, project_path),
            "version": label,
            "sequence": sequence,
            "first": not entries,
            "live_exists": live_name in entries,
            "existing": picked,
            "existing_versions": existing_versions,
            "more": len(rest),
            "others": rest,
        }

    def _next_version(self, dest: Path, base: str, ext: str, frames_count: bool, layered: bool) -> int:
        if layered:
            # Its files carry no version: any existing vNNN/ is taken, whatever its format.
            numbers = [version for version, _folder in self._store.version_folders(dest)]
            return max(numbers, default=0) + 1

        file_version = self._store.highest_file_version(dest, base, ext)
        if not frames_count:
            return file_version + 1
        return max(file_version, self._store.highest_sequence_version(dest, base, ext)) + 1

    def _entries(self, dest: Path) -> list[str]:
        """Entries of a publish folder as 'live/<file>' and 'vNNN/<file>' ('vNNN/' when empty), by name."""
        entries: list[str] = []
        live_folder = dest / LIVE_LABEL
        if live_folder.is_dir():
            entries += [f"{LIVE_LABEL}/{name}" for name in self._listed_files(live_folder)]

        for _version, folder in self._store.version_folders(dest):
            names = self._listed_files(folder)
            entries += [f"{folder.name}/{name}" for name in names] if names else [f"{folder.name}/"]

        return sorted(entries, key=str.lower)

    def _listed_files(self, folder: Path) -> list[str]:
        names: list[str] = []
        for path in folder.iterdir():
            if path.is_file() and self._store.is_listed(path.name):
                names.append(path.name)
        return names

    def _most_telling(
        self, dest: Path, base: str, ext: str, sequence: bool, layered: bool, entries: list[str]
    ) -> list[str]:
        """The previous version of this format, then the LIVE of the other formats."""
        picked: list[str] = []
        if layered:
            previous = self._previous_layered_entry(dest, base, ext, entries)
        else:
            previous = self._previous_entry(dest, base, ext, sequence)
        if previous and previous in entries:
            picked.append(previous)

        for other in self._store.live_extensions(dest, base):
            if other.lower() == ext.lower():
                continue
            name = f"{LIVE_LABEL}/{base}_{LIVE_LABEL}{other}"
            if name in entries and len(picked) < MAX_SHOWN:
                picked.append(name)

        return picked

    def _previous_entry(self, dest: Path, base: str, ext: str, sequence: bool) -> str | None:
        if sequence:
            top = self._store.highest_sequence_version(dest, base, ext)
            return f"{format_version(top)}/" if top else None

        top = self._store.highest_file_version(dest, base, ext)
        return f"{format_version(top)}/{base}_{format_version(top)}{ext}" if top else None

    def _previous_layered_entry(self, dest: Path, base: str, ext: str, entries: list[str]) -> str | None:
        for _version, folder in reversed(self._store.version_folders(dest)):
            name = f"{folder.name}/{base}{ext}"
            if name in entries:
                return name
        return None


def _relative(dest: Path, project_path: Path) -> str:
    try:
        return dest.relative_to(project_path).as_posix()
    except ValueError:
        return dest.as_posix()

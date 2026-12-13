"""Next version of a publish: reads what exists through a store, so a test can use memory instead of disk."""

from __future__ import annotations

from typing import Protocol

from flux_example.core.versions import VersionNameError, format_version, parse_version


class VersionStore(Protocol):
    """Where the version folders of one publish live (disk, memory, a remote pipe...)."""

    def folder_names(self) -> list[str]:
        """Names of the folders found, in any order."""
        ...


def next_version_folder(store: VersionStore) -> str:
    """The folder name the next publish goes to: one past the highest version, v001 when there is none."""
    numbers: list[int] = []
    for name in store.folder_names():
        # Other folders (last/, _trash...) live next to the versions: they are not versions, skip them.
        try:
            numbers.append(parse_version(name))
        except VersionNameError:
            continue

    return format_version(max(numbers, default=0) + 1)

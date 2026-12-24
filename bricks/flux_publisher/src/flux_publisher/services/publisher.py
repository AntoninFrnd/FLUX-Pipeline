"""Publisher: put a work file into the publish layout, write its note, tell the journal, run the after-publish hooks.

A publish has two halves. Resolve: the logical name and its publish folder, no side effect. Copy: the store writes
the immutable vNNN and derives LIVE (ADR 0017, 0097), then the note, the journal entry and the hooks follow.
"""

from __future__ import annotations

from pathlib import Path

from flux_naming.naming import format_version, get_base_name, parse_filename
from flux_runtime.logs import get_logger

from flux_publisher.core.errors import PublishError
from flux_publisher.core.ports import AfterPublish, PublishJournal, PublishStore
from flux_publisher.core.publish_names import file_extension, publish_filename

log = get_logger(__name__)


class Publisher:
    """Publishes into the layout of *store*; *journal* records each publish, *after_publish* runs on each version."""

    def __init__(self, store: PublishStore, journal: PublishJournal, after_publish: AfterPublish) -> None:
        self._store = store
        self._journal = journal
        self._after_publish = after_publish

    def publish_file(
        self,
        source_path: Path,
        project_path: Path,
        description: str,
        user: str,
        project_name: str = "",
        target_name: str | None = None,
        soft: str = "",
    ) -> Path | None:
        """Publish *source_path* into its folder of *project_path*; the LIVE path, None when its name does not resolve.

        Raises PublishError like `copy_publish`.

        *target_name* names a source that is not token-named (see `publish_filename`); *soft* is the publishing
        software, empty = guessed from the extension downstream.
        """
        filename = publish_filename(source_path, target_name)
        if parse_filename(filename) is None:
            log.error("Unparseable filename: %s", filename)
            return None

        dest_folder = self._store.resolve_folder(project_path, filename)
        if dest_folder is None:
            log.error("Cannot resolve publish path for: %s", filename)
            return None

        project = project_name or project_path.name
        return self.copy_publish(source_path, dest_folder, filename, description, user, project, soft)

    def copy_publish(
        self,
        source_path: Path,
        dest_folder: Path,
        filename: str,
        description: str,
        user: str,
        project_name: str,
        soft: str = "",
        element: str = "",
    ) -> Path:
        """Write *source_path* as the next version in the resolved *dest_folder*; the LIVE path.

        *filename* is the logical FLUX name: it only gives the base name. *element* is the one element of a shot that
        the file is about. Returns the version file when LIVE is a
        .link. Raises PublishError when the source is refused or cannot be copied (nothing published), and when
        LIVE stayed on the older version (the new version is written, with its note, and the hooks have run).
        """
        problem = self._store.source_problem(source_path, dest_folder)
        if problem:
            raise PublishError(problem)

        dest_folder.mkdir(parents=True, exist_ok=True)
        base = get_base_name(filename)
        extension = file_extension(source_path.name)

        try:
            active, version = self._store.write_version(source_path, dest_folder, base, user, element)
        except OSError as exc:
            log.error("File copy failed: %s", exc)
            raise PublishError(f"Copie de {source_path.name} impossible : {exc}") from exc

        if element:
            extension = f"_{element}{extension}"
        label = format_version(version)
        # The note sits in the publish folder: it spans every version and format.
        self._store.append_note(dest_folder, base, label, description, user)
        # The journal gets the versioned name, so the history shows each version, and the folder to open.
        self._journal(user, f"{base}_{label}{extension}", project_name, active.parent, soft)
        log.info("Published %s -> %s (%s)", filename, active, label)

        # The hooks work on the immutable version, never on LIVE.
        version_file = self._store.version_file(dest_folder, base, version, extension)
        self._after_publish(dest_folder, base, extension, version_file, user)

        problem = self._store.last_problem(dest_folder, base, extension, version)
        if problem:
            raise PublishError(problem)
        return active

    def finalize_publish(
        self,
        dest_folder: Path,
        base: str,
        ext: str,
        ver: int,
        *,
        is_sequence: bool = False,
        pattern: str | None = None,
        user: str = "",
    ) -> Path | None:
        """Derive LIVE once a writer has rendered version *ver* in place, then run the hooks on a single file."""
        active = self._store.finalize_rendered(dest_folder, base, ext, ver, is_sequence, pattern, user)
        if active is not None and not is_sequence:
            self._after_publish(dest_folder, base, ext, self._store.version_file(dest_folder, base, ver, ext), user)
        return active

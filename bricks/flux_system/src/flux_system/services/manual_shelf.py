"""Ship the FLUX manuals (HTML) into <FLUX_ROOT>/FLUX_DOC so every artist finds them there.

Two documents: the FLUX manual (FLUX_Manuel.html, hand written) and the Flows manual (FLUX_Flows.html, built from
docs/user/flows/ by flows_manual). Settings > Doc shows one tab per document.

ADR 0049: the manual used to land in FLUX_UPDATE (next to the installers). It now lives in FLUX_DOC; the old copy in
FLUX_UPDATE is removed, but only when it is the FLUX manual.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from flux_runtime.logs import get_logger

from flux_system.core.ports import OptionalDir

log = get_logger(__name__)

MANUAL_FILENAME = "FLUX_Manuel.html"
FLOWS_FILENAME = "FLUX_Flows.html"
DOC_DIRNAME = "FLUX_DOC"
LEGACY_DIRNAME = "FLUX_UPDATE"
# Every FLUX manual carries this title: a file without it is not ours and is never removed.
_MANUAL_MARKER = b"<title>Manuel de FLUX</title>"
_START_BYTES = 4096


class ManualShelf:
    """The bundled manuals and the copies of the workspace."""

    def __init__(self, manual_source: Path, flows_source: Path, doc_dir: OptionalDir, update_dir: OptionalDir) -> None:
        """*manual_source*, *flows_source*: the files shipped with the app.

        *doc_dir*, *update_dir*: FLUX_DOC and FLUX_UPDATE of the workspace, None before first launch.
        """
        self._manual_source = manual_source
        self._flows_source = flows_source
        self._doc_dir = doc_dir
        self._update_dir = update_dir

    def ensure_in_root(self, root: Path) -> Path | None:
        """Manuals into <root>/FLUX_DOC, old copy out of <root>/FLUX_UPDATE."""
        doc_dir = root / DOC_DIRNAME
        ensure_manual(doc_dir, self._flows_source, filename=FLOWS_FILENAME)
        return ensure_manual(doc_dir, self._manual_source, legacy_dir=root / LEGACY_DIRNAME)

    def ensure_in_workspace(self) -> Path | None:
        """Same as ensure_in_root, on the configured workspace (no-op before first launch)."""
        doc_dir = self._doc_dir()
        if doc_dir is None:
            return None

        ensure_manual(doc_dir, self._flows_source, filename=FLOWS_FILENAME)
        return ensure_manual(doc_dir, self._manual_source, legacy_dir=self._update_dir())

    def manual_path(self, doc: str = "flux") -> Path | None:
        """The manual to show (*doc*: flux or flows): the bundled copy (installed with the app, no network read),
        else the FLUX_DOC copy on the shared root."""
        if doc == "flows":
            source, filename = self._flows_source, FLOWS_FILENAME
        else:
            source, filename = self._manual_source, MANUAL_FILENAME

        if source.is_file():
            return source

        try:
            doc_dir = self._doc_dir()
        except (OSError, RuntimeError):
            return None

        if doc_dir is not None and (doc_dir / filename).is_file():
            return doc_dir / filename

        return None


def ensure_manual(
    doc_dir: Path,
    source: Path,
    legacy_dir: Path | None = None,
    filename: str = MANUAL_FILENAME,
) -> Path | None:
    """Copy the bundled manual into *doc_dir* when missing or different.

    When *legacy_dir* is given, the stale copy left there by older FLUX versions is removed (only when it is the FLUX
    manual, see remove_legacy_manual). Returns the destination path, or None when there is nothing to copy.
    """
    if not source.is_file():
        log.warning("Manual not bundled: %s", source)
        return None

    destination = doc_dir / filename
    try:
        # Size first: a different size means a different manual without reading the copy on the share
        # (every backend start runs this).
        if not _same_file(destination, source):
            doc_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            log.info("Manual copied to %s", destination)
    except OSError as exc:  # read-only share, file open elsewhere: never fatal
        log.warning("Manual copy to %s failed: %s", destination, exc)
        return None

    if legacy_dir is not None:
        remove_legacy_manual(legacy_dir, source)

    return destination


def remove_legacy_manual(legacy_dir: Path, source: Path) -> bool:
    """Delete <legacy_dir>/FLUX_Manuel.html when it is the FLUX manual. Never fatal."""
    old = legacy_dir / MANUAL_FILENAME
    try:
        if not old.is_file() or not _is_flux_manual(old, source):
            return False

        old.unlink()
    except OSError as exc:
        log.warning("Old manual %s not removed: %s", old, exc)
        return False

    log.info("Old manual removed from %s", legacy_dir)
    return True


def _same_file(destination: Path, source: Path) -> bool:
    if not destination.is_file() or destination.stat().st_size != source.stat().st_size:
        return False

    return destination.read_bytes() == source.read_bytes()


def _is_flux_manual(path: Path, source: Path) -> bool:
    data = path.read_bytes()
    if source.is_file() and data == source.read_bytes():
        return True

    return _MANUAL_MARKER in data[:_START_BYTES]

# publish_core.py — core publish pipeline: version write, logs, after-publish hooks.

from __future__ import annotations

from pathlib import Path

from core.logger import get_logger
from core.paths import ensure_dir
from features.activity.api import log_publish
from flux_naming.naming import format_version, get_base_name, parse_filename
from core.publish_store.last_pointer import full_ext
from core.publish_store.modif_log import append_log
from core.publish_store.publish_layout import (
    finalize_rendered_version, flat_version_path, publish_into_layout,
)
from core.publish_store.resolve import resolve_publish_path

log = get_logger(__name__)


# ── logical filename ─────────────────────────────────────────────────────────

def resolve_publish_filename(source_path: Path, target_name: str | None = None) -> str:
    """Return the logical FLUX filename to publish under.

    *target_name* : when the source file is NOT named with FLUX tokens (e.g. a
    local image ``Capture.png``), the caller passes the composed token name
    (``proj_char_hero_ref_reference_main``). The source then only provides the bytes and its
    extension; the destination is named from *target_name*. When omitted, the
    source filename itself must be a valid FLUX name (DCC exports already are).
    """
    if target_name:
        return target_name if Path(target_name).suffix else f"{target_name}{source_path.suffix}"
    return source_path.name


# ── copy half ──────────────────────────────────────────────────────────────────

def copy_publish(
    source_path: Path,
    dest_folder: Path,
    filename: str,
    description: str,
    user: str,
    project_name: str,
    soft: str = "",
) -> Path | None:
    """Archive the previous version and copy *source_path* into *dest_folder*.

    This is the copy half of a publish. It does NOT resolve anything: it consumes
    an already-resolved destination folder (the output of ``resolve_publish_path``
    / ``build_output_path``) instead of recomputing the path itself.

    Steps:
      1. Write the immutable vNNN/<base>_vNNN.ext, then derive last/ (ADR 0017, 0097)
      2. Append entry to modif_logs.json
      3. Append event to activite.json

    *filename* is the logical FLUX name; it only supplies the base name for the
    archived/active files. *dest_folder* is where they land.

    Returns the LAST path (or the version file when LAST is a .link) on success,
    None on failure.
    """
    ensure_dir(dest_folder)

    base_name = get_base_name(filename)

    try:
        dest_path, new_ver = publish_into_layout(source_path, dest_folder, base_name, user=user)
    except OSError as e:
        log.error("File copy failed: %s", e)
        return None

    # modif log stays at the shared publish folder (spans all versions/formats)
    append_log(dest_folder, base_name, format_version(new_ver), description, user)
    # Log the VERSIONED name (not the last alias) so the publish history shows each
    # distinct version; dest_path.parent is the publish folder for the "open folder" UX.
    versioned_name = f"{base_name}_{format_version(new_ver)}{full_ext(source_path.name)}"
    log_publish(user, versioned_name, project_name, dest_folder=dest_path.parent, soft=soft)

    log.info("Published %s → %s (v%03d)", filename, dest_path, new_ver)
    # ADR 0019: proxy layer + asset (component) refresh, both on the immutable version.
    from features.usd.api import after_usd_publish

    ext = full_ext(source_path.name)
    after_usd_publish(dest_folder, base_name, ext,
                      flat_version_path(dest_folder, base_name, new_ver, ext), user=user)
    return dest_path


def finalize_publish(dest_folder: Path, base: str, ext: str, ver: int, *,
                     is_sequence: bool = False, pattern: str | None = None,
                     user: str = "") -> Path | None:
    """finalize_rendered_version + the USD hooks, for a writer that can render USD in place."""
    active = finalize_rendered_version(dest_folder, base, ext, ver, is_sequence=is_sequence,
                                       pattern=pattern, user=user)
    if active is not None and not is_sequence:
        from features.usd.api import after_usd_publish

        after_usd_publish(dest_folder, base, ext, flat_version_path(dest_folder, base, ver, ext),
                          user=user)
    return active


# ── main publish ───────────────────────────────────────────────────────────────

def publish_file(
    source_path: Path,
    project_path: Path,
    description: str,
    user: str,
    project_name: str = "",
    target_name: str | None = None,
    soft: str = "",
) -> Path | None:
    """Publish *source_path* into the correct folder inside *project_path*.

    *soft* : the software that publishes (Flows OnPublish filter), empty = from the extension.

    Thin wrapper over the two halves of a publish:
      1. resolve  -> logical name + destination folder (no side effect)
      2. copy     -> archive previous version, copy, write logs

    *target_name* : see :func:`resolve_publish_filename`.

    Returns the destination LAST path on success, None on failure.
    """
    filename = resolve_publish_filename(source_path, target_name)
    if parse_filename(filename) is None:
        log.error("Unparseable filename: %s", filename)
        return None

    dest_folder = resolve_publish_path(project_path, filename)
    if dest_folder is None:
        log.error("Cannot resolve publish path for: %s", filename)
        return None

    return copy_publish(
        source_path,
        dest_folder,
        filename,
        description,
        user,
        project_name or project_path.name,
        soft=soft,
    )


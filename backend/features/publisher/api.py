"""Public door of publisher: the only module other code imports from features.publisher.

The engine is the flux_publisher brick (bricks/flux_publisher). This door plugs in what only FLUX knows: the
publish layout of core.publish_store (token resolve, vNNN + LIVE with its USD pointer layers, modif_logs.json
through the repository), the activity journal (log_publish, which also fires the Flows OnPublish event) and the
USD hooks after a publish (features.usd.api). Services are built at each call, so tests that patch core.* or this
door are followed. The DCC plugins, the actions, the routes and the Flows nodes publish through these functions.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from core.publish_store import live_lock, modif_log, publish_layout, resolve
from flux_naming.naming import format_version
from flux_publisher import (
    DEFAULT_COLOR_IN,
    DEFAULT_COLOR_OUT,
    ConformSummary,
    DestinationPreview,
    Publisher,
    PublishError,
    PublishNote,
    PublishNotes,
    conform_set,
    expand_inputs,
    is_texture_source,
)
from flux_publisher import publish_filename as resolve_publish_filename
from flux_runtime.logs import get_logger

from features.activity.api import log_publish
from features.publisher import frames_publish, usd_publish
from features.publisher.frames_publish import FramesTarget, RenderedFrames
from features.publisher.usd_publish import SceneExport, UsdPublished, UsdPublishRefusedError, UsdPublishRequest
from features.usd import api as usd_api

__all__ = [
    "DEFAULT_COLOR_IN",
    "DEFAULT_COLOR_OUT",
    "ConformSummary",
    "FramesTarget",
    "PublishError",
    "RenderedFrames",
    "SceneExport",
    "UsdPublishRefusedError",
    "UsdPublishRequest",
    "UsdPublished",
    "conform_set",
    "copy_publish",
    "destination_preview",
    "expand_inputs",
    "file_log",
    "finalize_publish",
    "is_texture_source",
    "live_lock_of",
    "log_publish",
    "publish_file",
    "publish_frames",
    "publish_message",
    "publish_notes",
    "publish_usd_department",
    "resolve_publish_filename",
    "usd_steps",
]

log = get_logger(__name__)

_heard: ContextVar[list[str] | None] = ContextVar("publish_warnings", default=None)


@contextmanager
def hearing_warnings() -> Generator[list[str], None, None]:
    """What went wrong after the publishes made inside the block, on this thread: a proxy not made, an asset or a shot
    that did not follow.

    A block and not a return value: a publish may go through the action engine, which only hands a path back.
    """
    warnings: list[str] = []
    token = _heard.set(warnings)
    try:
        yield warnings
    finally:
        _heard.reset(token)


def publish_file(
    source_path: Path,
    project_path: Path,
    description: str,
    user: str,
    project_name: str = "",
    target_name: str | None = None,
    soft: str = "",
) -> Path | None:
    """Publish *source_path* into its folder of *project_path*; the LIVE path, None when its name does not resolve.

    Raises PublishError, whose message is for the artist, when the publish is refused or LIVE stayed behind.
    """
    return _publisher().publish_file(source_path, project_path, description, user, project_name, target_name, soft)


def copy_publish(
    source_path: Path,
    dest_folder: Path,
    filename: str,
    description: str,
    user: str,
    project_name: str,
    soft: str = "",
) -> Path:
    """Write *source_path* as the next version in an already resolved *dest_folder*; the LIVE path, or PublishError."""
    return _publisher().copy_publish(source_path, dest_folder, filename, description, user, project_name, soft)


def usd_steps() -> dict[str, str]:
    """The step where each USD department publishes."""
    return usd_publish.steps_of_departments()


def publish_usd_department(request: UsdPublishRequest, export: Callable[[Path], SceneExport]) -> UsdPublished:
    """Publish one department of an asset, or one animated element of a shot, as USD.

    *export* writes the USD of the software in the file it is given.
    See `usd_publish.publish_usd_department` for what it raises.
    """
    return usd_publish.publish_usd_department(request, export, _FluxPublishStore(), _journal)


def publish_frames(frames: RenderedFrames, target: FramesTarget, note: str, user: str) -> str:
    """Publish the images that a farm has rendered as a version of a shot; its label, or PublishError."""
    return frames_publish.publish_frames(frames, target, note, user, _journal)


def finalize_publish(
    dest_folder: Path,
    base: str,
    ext: str,
    ver: int,
    *,
    is_sequence: bool = False,
    pattern: str | None = None,
    user: str = "",
) -> Path | None:
    """Derive LIVE once a writer rendered version *ver* in place, with the same USD hooks as a publish."""
    return _publisher().finalize_publish(
        dest_folder, base, ext, ver, is_sequence=is_sequence, pattern=pattern, user=user
    )


def live_lock_of(published: Iterable[str | Path]) -> dict[str, str] | None:
    """{version, by, reason} of the lock that kept live away from these new versions, None when live moved."""
    for path in published:
        try:
            lock = live_lock.lock_over(Path(path))
        except OSError as exc:  # the publish itself succeeded
            log.warning("Live lock of %s not read: %s", path, exc)
            continue
        if lock is not None:
            return {"version": lock.version, "by": lock.by, "reason": lock.reason}
    return None


def publish_message(version: str, lock: dict[str, str] | None) -> str:
    """What the artist reads once *version* is written, under the *lock* that `live_lock_of` answered."""
    if lock is None:
        return "Publish réussi"
    return f"{version} est publiée, live reste sur {lock['version']}, bloquée par {lock['by']}"


def destination_preview(
    project_path: Path, base: str, ext: str, sequence: bool = False, layered: bool = False, rendered: bool = False
) -> dict[str, object] | None:
    """The publisher's Destination card of *base* + *ext*, None when its folder does not resolve."""
    return DestinationPreview(_FluxPublishStore()).destination_preview(
        project_path, base, ext, sequence, layered, rendered
    )


def publish_notes(project_path: str | Path, rel_path: str) -> dict[str, object]:
    """The note of the published file *rel_path* and the history of its base."""
    return PublishNotes(_FluxPublishStore()).publish_notes(project_path, rel_path)


def file_log(project_path: str | Path, rel_path: str) -> dict[str, object]:
    """The notes of *rel_path* and its folder's whole modif_logs.json."""
    return PublishNotes(_FluxPublishStore()).file_log(project_path, rel_path)


def _publisher() -> Publisher:
    # log_publish is read from this module at each call, so a test patching the door is followed.
    return Publisher(_FluxPublishStore(), _journal, _after_usd_publish)


def _journal(user: str, filename: str, project: str, dest_folder: Path, soft: str) -> object:
    return log_publish(user, filename, project, dest_folder=dest_folder, soft=soft)


def _after_usd_publish(dest_folder: Path, base: str, ext: str, version_file: Path, user: str) -> object:
    """Proxy layer, then asset component and shot stage refresh, on the immutable version, never on LIVE."""
    # usd_api resolves its names on access: pxr loads on the first publish, never when the backend starts.
    hooked = usd_api.after_usd_publish(dest_folder, base, ext, version_file, user=user)

    warnings = _heard.get()
    if warnings is None:
        return hooked
    if hooked["proxy_problem"]:
        warnings.append(f"proxy USD non fait : {hooked['proxy_problem']}")
    if hooked["asset"] is not None or hooked["asset_problem"]:
        warnings.extend(usd_api.not_followed(hooked["asset"], hooked["asset_problem"]))
    return hooked


class _FluxPublishStore:
    """The PublishStore port over core.publish_store, read through its modules so patches on them are followed."""

    def resolve_folder(self, project_path: Path, filename: str) -> Path | None:
        return resolve.resolve_publish_path(project_path, filename)

    def source_problem(self, source: Path, folder: Path) -> str:
        if source.is_file() and source.stat().st_size == 0:
            return f"{source.name} est vide (0 octet) : rien n'est publié."
        # The number does not matter: every version folder sits at the same depth.
        return usd_api.usd_source_problem(source, folder / format_version(0))

    def last_problem(self, folder: Path, base: str, extension: str, version: int) -> str:
        return publish_layout.last_problem(folder, base, extension, version)

    def write_version(self, source: Path, folder: Path, base: str, user: str, element: str) -> tuple[Path, int]:
        if source.suffix.lower() not in usd_api.USD_EXTS:
            return self._copy_version(source, folder, base, user, element)
        try:
            with usd_api.self_contained(source, folder) as ready:
                return self._copy_version(ready, folder, base, user, element)
        except usd_api.UsdFileError as exc:
            raise PublishError(str(exc)) from exc

    def _copy_version(self, source: Path, folder: Path, base: str, user: str, element: str) -> tuple[Path, int]:
        # publish_layout is legacy code whose untyped `settings: dict` parameter pyright strict flags.
        return publish_layout.publish_into_layout(  # pyright: ignore[reportUnknownMemberType]
            source, folder, base, user=user, element=element
        )

    def finalize_rendered(
        self, folder: Path, base: str, extension: str, version: int, is_sequence: bool, pattern: str | None, user: str
    ) -> Path | None:
        return publish_layout.finalize_rendered_version(
            folder, base, extension, version, is_sequence=is_sequence, pattern=pattern, user=user
        )

    def version_file(self, folder: Path, base: str, version: int, extension: str) -> Path:
        return publish_layout.flat_version_path(folder, base, version, extension)

    def version_folders(self, folder: Path) -> list[tuple[int, Path]]:
        return publish_layout.version_dirs(folder)

    def highest_file_version(self, folder: Path, base: str, extension: str) -> int:
        return publish_layout.highest_flat_version(folder, base, extension)

    def highest_sequence_version(self, folder: Path, base: str, extension: str) -> int:
        return publish_layout.highest_sequence_version(folder, base, extension)

    def is_listed(self, name: str) -> bool:
        return publish_layout.is_listed(name)

    def live_extensions(self, folder: Path, base: str) -> list[str]:
        return publish_layout.live_extensions(folder, base)

    def live_version_label(self, folder: Path, base: str, extension: str) -> str | None:
        return publish_layout.live_version_label(folder, base, extension)

    def append_note(self, folder: Path, base: str, version_label: str, description: str, user: str) -> object:
        return modif_log.append_log(folder, base, version_label, description, user)

    def read_notes(self, folder: Path) -> list[PublishNote]:
        return modif_log.read_logs(folder)

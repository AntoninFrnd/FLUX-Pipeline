"""Publishes the open Blender scene, or its selection, under a FLUX name."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.constants import DEFAULT_PADDING
from core.paths import ensure_dir
from core.publish_store.modif_log import append_log
from core.publish_store.publish_layout import last_problem, publish_into_layout
from core.publish_store.resolve import resolve_publish_path
from features.activity.api import log_publish
from flux_naming.naming import format_version, get_base_name, parse_filename
from flux_runtime.logs import get_logger

from dcc.blender.client import BlenderClient

log = get_logger(__name__)

EXTENSIONS = (".blend", ".abc", ".fbx", ".obj", ".glb", ".usd", ".usda", ".usdc")
# A long animation is written frame by frame.
_EXPORT_TIMEOUT_S = 4 * 3600.0


class BlenderPublishError(RuntimeError):
    """Nothing was published; the message is for the artist."""


@dataclass(frozen=True)
class BlenderPublish:
    """What to publish. Without *frames* the file is still, without *selected* it holds the whole scene."""

    project_path: Path
    project_name: str
    filename: str
    extension: str
    user: str
    description: str = ""
    selected: bool = False
    frames: tuple[int, int] | None = None


@dataclass(frozen=True)
class Published:
    """The live file and its version."""

    path: Path
    version: int

    @property
    def version_name(self) -> str:
        """v001"""
        return format_version(self.version, DEFAULT_PADDING)


def publish_blender(request: BlenderPublish, client: BlenderClient) -> Published:
    """Blender writes the file, FLUX makes it the next version."""
    extension = request.extension.lower()
    if extension not in EXTENSIONS:
        raise BlenderPublishError(f"Blender n'ecrit pas les fichiers {extension}")
    folder = resolve_publish_path(request.project_path, request.filename)
    if folder is None:
        raise BlenderPublishError(f"FLUX ne sait pas ou ranger {request.filename}")
    ensure_dir(folder)

    base = get_base_name(request.filename)
    written = folder / f"{base}_FLUX_TMP{extension}"
    try:
        _export(request, written, client)
        path, version = publish_into_layout(written, folder, base, user=request.user)
    except OSError as exc:
        raise BlenderPublishError(f"Le fichier n'a pas pu etre range : {exc}") from exc
    finally:
        written.unlink(missing_ok=True)

    published = Published(path, version)
    _record(request, folder, base, published)
    problem = last_problem(folder, base, path.suffix, version)
    if problem:
        raise BlenderPublishError(problem)
    return published


def _export(request: BlenderPublish, path: Path, client: BlenderClient) -> None:
    payload = {
        "action": "export",
        "path": path.as_posix(),
        "selected": request.selected,
        "frames": request.frames,
        "root": _usd_root(request.filename),
    }
    answer = client.verb(payload, _EXPORT_TIMEOUT_S)
    if not answer.get("ok"):
        raise BlenderPublishError(str(answer.get("error") or "Blender ne repond pas"))
    if not path.is_file() or path.stat().st_size == 0:
        raise BlenderPublishError("Blender n'a rien ecrit : rien n'est publie")


def _usd_root(filename: str) -> str:
    """The prim that holds the scene: an asset is under its own name, like from every other software."""
    tokens = parse_filename(filename)
    if not tokens or not tokens["name"]:
        return "/root"
    return "/" + tokens["name"]


def _record(request: BlenderPublish, folder: Path, base: str, published: Published) -> None:
    """The history of the file and the activity of the project; the file is published even if they fail."""
    try:
        append_log(
            folder_path=folder,
            name=published.path.name,
            version=published.version_name,
            modification=request.description or "Blender publish",
            user=request.user,
        )
        log_publish(
            user=request.user,
            filename=f"{base}_{published.version_name}{published.path.suffix}",
            project=request.project_name,
            dest_folder=published.path.parent,
            soft="blender",
        )
    except OSError as exc:
        log.warning("publish not recorded: %s", exc)

"""Publish a file into the project folders, with the optional .tx conform and USD proxy."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from core import config
from core.paths import get_project_path
from core.publish_store import copy_limits, live_texture, resolve
from fastapi import APIRouter, HTTPException
from features.publisher.api import (
    PublishError,
    destination_preview,
    hearing_warnings,
    is_texture_source,
    live_lock_of,
    publish_file,
    publish_message,
    resolve_publish_filename,
)
from flux_runtime.logs import get_logger
from flux_runtime.pools import HEAVY
from pydantic import BaseModel

log = get_logger(__name__)
router = APIRouter()


class PublishRequest(BaseModel):
    source_path: str  # absolute path to the file to publish
    project_name: str
    description: str = ""
    user: str | None = None  # defaults to current user
    target_name: str | None = None  # composed FLUX name when the source isn't token-named
    tx_only: bool = False  # texture: publish its .tx instead of the image (lighter)


class PublishResult(BaseModel):
    success: bool
    dest_path: str | None
    message: str
    # Populated only when texture conform is enabled and the file was a texture.
    tx_paths: list[str] | None = None
    # Populated only when USD proxy is enabled and the file was a USD asset.
    proxy_path: str | None = None
    # {version, by, reason} when the live version is locked: the publish did not move it.
    live_lock: dict[str, str] | None = None
    # Why an asset or a shot that reads the file did not take it in.
    warnings: list[str] = []


@router.get("/destination")
def publish_destination(
    project: str, base: str, ext: str, sequence: bool = False, layered: bool = False, rendered: bool = False
) -> dict[str, Any]:
    """Read-only preview of the folder a publish of *base* + *ext* lands in."""
    project_path = get_project_path(project)
    if not project_path.exists():
        raise HTTPException(status_code=400, detail=f"Projet introuvable : {project}")
    info = destination_preview(project_path, base, ext, sequence, layered, rendered)
    if info is None:
        raise HTTPException(status_code=422, detail="Destination non résolue")
    return info


@router.get("/queue")
def publish_queue() -> dict[str, Any]:
    """Publish copies running / waiting in this backend (copy_limits caps)."""
    return copy_limits.status()


@router.post("", response_model=PublishResult)
async def publish(req: PublishRequest) -> PublishResult:
    """Publish a file into the pipeline folder structure."""
    user = req.user or config.get_current_user() or "unknown"
    source = Path(req.source_path)

    if not source.exists():
        raise HTTPException(status_code=400, detail=f"Fichier source introuvable : {source}")

    project_path = get_project_path(req.project_name)
    if not project_path.exists():
        raise HTTPException(status_code=400, detail=f"Projet introuvable : {req.project_name}")

    loop = asyncio.get_running_loop()

    # "Only .tx": convert first, then publish the .tx itself (see convert_to_tx for
    # why the image is never published then deleted).
    tx_only_done = False
    if req.tx_only:
        source, target_name, tx_only_done = await loop.run_in_executor(
            None, lambda: _source_as_tx(source, req.target_name)
        )
        req.target_name = target_name

    # Engine path (default; FLUX_LEGACY_PUBLISH falls back to legacy). Same UI,
    # same endpoint, same response shape. The runner runs publish.yml, which
    # resolves then reuses copy_publish, so both paths land the file identically.
    from flux_actions.switch import engine_publish_enabled  # noqa: PLC0415 - loads pxr

    if engine_publish_enabled("local"):
        from flux_actions.runner import run_publish_action  # noqa: PLC0415 - loads pxr

        run = run_publish_action
    else:
        run = publish_file

    def run_hearing_warnings() -> tuple[Path | None, list[str]]:
        with hearing_warnings() as warnings:
            written = run(source, project_path, req.description, user, req.project_name, req.target_name)
        return written, warnings

    try:
        dest, warnings = await loop.run_in_executor(HEAVY, run_hearing_warnings)
    except PublishError as exc:
        return PublishResult(success=False, dest_path=None, message=str(exc))

    if dest is None:
        return PublishResult(
            success=False, dest_path=None, message=_failure_reason(source, project_path, req.target_name)
        )

    # Post-publish optimisation hooks (both opt-in, both best-effort: a failure
    # here never fails the publish itself).
    #   texture -> mipped/tiled .tx so Karma stops re-mipmapping at render time.
    #   USD asset -> decimated purpose=proxy geometry for lighter viewports.
    tx_paths = [str(dest)] if tx_only_done else await _maybe_conform_texture(Path(dest), loop)
    proxy_path = await _maybe_generate_proxy(Path(dest), loop)

    live_lock = live_lock_of([dest])
    return PublishResult(
        success=True,
        dest_path=str(dest),
        message=publish_message(Path(dest).parent.name, live_lock),
        tx_paths=tx_paths,
        proxy_path=proxy_path,
        live_lock=live_lock,
        warnings=warnings,
    )


def _source_as_tx(source: Path, target_name: str | None) -> tuple[Path, str | None, bool]:
    """(file to publish, target name, converted) for an "only .tx" publish.

    A non-texture or a failed conform keeps the source as is. A target name carrying
    the image extension gets ".tx" instead, so the publish is named after the .tx.
    """
    from dcc.texture_publish import convert_to_tx  # noqa: PLC0415 - loaded on use

    if not is_texture_source(source):
        return source, target_name, False
    files, _warnings = convert_to_tx([source], "Publish")
    tx = files[0]
    if tx.suffix.lower() != ".tx":
        return source, target_name, False
    if target_name and Path(target_name).suffix.lower() == source.suffix.lower():
        target_name = str(Path(target_name).with_suffix(".tx"))
    return tx, target_name, True


def _failure_reason(source: Path, project_path: Path, target_name: str | None) -> str:
    """Readable reason of a failed publish for the UI toast: an unresolved destination
    (unknown task token...) is named; anything else points to the logs."""
    try:
        filename = resolve_publish_filename(source, target_name)
        if resolve.resolve_publish_path(project_path, filename) is None:
            return resolve.explain_unresolved_publish(project_path, filename)
    # The reason is best-effort, never a second error.
    except Exception:
        log.exception("Cannot explain failed publish of %s", source)
    return "Publish échoué, voir les logs"


async def _maybe_conform_texture(dest: Path, loop: asyncio.AbstractEventLoop) -> list[str] | None:
    """Conform the just-published file to .tx when the opt-in flag is on.

    The .tx is written beside the version, then its LIVE follows the one of the image. Returns the .tx paths, or None
    when conform is off / the file is not a texture / conform failed (the publish already succeeded either way).
    """
    if not is_texture_source(dest):
        return None
    published = await loop.run_in_executor(None, live_texture.version_of, dest)
    if published is None:
        return await loop.run_in_executor(None, _conform_texture, dest)

    folder, base, version_file = published
    tx_paths = await loop.run_in_executor(None, _conform_texture, version_file)
    try:
        await loop.run_in_executor(None, live_texture.follow_texture, folder, base, dest.suffix)
    except OSError as exc:
        log.warning("Live .tx of %s not moved: %s", dest, exc)
    live_tx = dest.with_suffix(live_texture.TX_EXT)
    return [str(live_tx)] if tx_paths and live_tx.is_file() else tx_paths


def _conform_texture(source: Path) -> list[str] | None:
    """The .tx written beside *source*, None when the flag is off or the conversion failed."""
    from flux_actions.switch import conform_tx_colorconvert, conform_tx_enabled  # noqa: PLC0415 - loads pxr

    if not conform_tx_enabled():
        return None
    try:
        from flux_actions.runner import run_conform_texture_action  # noqa: PLC0415 - loads pxr

        result = run_conform_texture_action(source, colorconvert=conform_tx_colorconvert())
    # Conform must never break a publish.
    except Exception:
        log.exception("Texture conform .tx a échoué pour %s", source)
        return None
    if not result:
        log.warning("Texture conform .tx sans résultat pour %s", source)
        return None
    tx_paths = result.get("tx_paths") or None
    log.info("Texture conform .tx: %s -> %s", source.name, tx_paths)
    return tx_paths


async def _maybe_generate_proxy(dest: Path, loop: asyncio.AbstractEventLoop) -> str | None:
    """Proxy layer of this publish (purpose=proxy), or None when the flag is off.

    Authored beside the IMMUTABLE version, never beside LIVE: the asset
    references the proxy layer, and a LIVE pointer must stay a pointer. The publish
    hook (features/usd/publish_hooks) usually wrote it already, in which
    case this only reports its path back to the UI.
    """
    from core.publish_store import live_pointer as lp  # noqa: PLC0415 - loaded on use
    from features.usd.api import generate_proxy_layer, is_usd_asset, proxy_sibling  # noqa: PLC0415 - loads pxr
    from flux_actions.switch import proxy_usd_enabled  # noqa: PLC0415 - loads pxr

    dest = Path(dest)
    if not proxy_usd_enabled() or not is_usd_asset(dest):
        return None
    # A LIVE pointer layer is not a source: follow it to the version it targets.
    source = dest
    stem, ext, _role = lp.parse_published_name(dest.name)
    # The pointer module is not typed yet (USD rewrite), hence the cast.
    read_live = cast("Callable[[Path, str, str], dict[str, Any] | None]", lp.read_live)  # pyright: ignore[reportUnknownMemberType]
    info = await loop.run_in_executor(None, lambda: read_live(dest.parent, stem.rsplit("_", 1)[0], ext))
    if info and info.get("target"):
        target = dest.parent / str(info["target"])
        if target.is_file():
            source = target
    existing = proxy_sibling(source)
    if existing.is_file():
        return str(existing)
    path, _problem = await loop.run_in_executor(None, lambda: generate_proxy_layer(source))
    return path

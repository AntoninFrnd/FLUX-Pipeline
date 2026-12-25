"""render_shot.py — the RenderShot job of the dispatcher (ADR 0067): husk on a shot stage or a
published USD, one task per chunk of frames, whatever the backend.

Same choices as the Render tab (routers/render.py _submit, ADR 0015): freeze LIVE -> vNNN
by default (shot: a frozen stage version; USD: the vNNN behind its LIVE), frame range from
the production (shot) or the USD root layer, output <shot>/render/<task>/main/vNNN/<name>.$F4.exr
(USD: <publish folder>/render/vNNN),
husk delegate per renderer. The paths go through the backend (UNC on the farm).
plan(dry=True) writes nothing (no stage version, no folder): it describes the job.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from flux_dispatcher import DispatchError, DispatchJob

RENDERERS = ("karma", "renderman")


def _usd_range(path: Path) -> tuple[int, int] | None:
    from core.publish_store.usd_pointer import read_usd_root_info  # noqa: PLC0415 - loads pxr

    try:
        info = read_usd_root_info(path)
    except Exception:  # noqa: BLE001 - unreadable USD: the user gives the range
        return None
    if "startTimeCode" in info and "endTimeCode" in info:
        return int(float(info["startTimeCode"])), int(float(info["endTimeCode"]))
    return None


def _source(
    project_path: Path, user: str, seq: str, shot: str, usd: str, renderer: str, freeze: bool, dry: bool
) -> dict[str, Any]:
    """usd to render, name, folder, frame range, frozen flag, warnings, render settings."""
    from features.render import api as render_api  # noqa: PLC0415 - loaded on use
    from features.usd import api as usd_api  # noqa: PLC0415 - loads pxr

    if usd:
        path = Path(usd)
        if not path.is_file():
            raise DispatchError(f"USD introuvable : {path}")
        frozen = render_api.freeze_usd(path, freeze=freeze)  # read only: picks the vNNN behind the LIVE
        from flux_naming.naming import get_base_name  # noqa: PLC0415 - loaded on use

        return {
            "usd": frozen["usd"],
            "name": get_base_name(path.name),
            "folder": render_api.usd_render_folder(path),
            "range": _usd_range(path),
            "frozen": frozen["frozen"],
            "warnings": frozen["warnings"],
            "settings": "",
        }
    if not (seq and shot):
        raise DispatchError("RenderShot attend un plan (seq + shot) ou un USD publie")
    try:
        name = usd_api.render_name(project_path, seq, shot)
        live = usd_api.shot_live_file(project_path, seq, shot)
    except ValueError as exc:
        raise DispatchError(str(exc)) from None
    folder = render_api.shot_render_folder(project_path, seq, shot)
    rng = usd_api.read_frame_ranges(project_path).get((seq, shot))
    if rng is None and live.is_file():
        rng = _usd_range(live)
    if dry:
        note = ["copierait le plan, ses versions figées"] if freeze else ["copierait le plan"]
        return {
            "usd": str(live),
            "name": name,
            "folder": folder,
            "range": rng,
            "frozen": False,
            "warnings": note,
            "settings": "",
        }
    prepare = render_api.freeze_shot if freeze else render_api.live_shot
    try:
        frozen = prepare(project_path, seq, shot, user=user)
    except (FileNotFoundError, ValueError, usd_api.UsdFileError) as exc:
        raise DispatchError(str(exc)) from None
    return {
        "usd": frozen["usd"],
        "name": name,
        "folder": folder,
        "range": rng,
        "frozen": frozen["frozen"],
        "warnings": frozen["warnings"],
        "settings": usd_api.farm_settings(Path(str(frozen["usd"])), renderer),
    }


def _next_dir(folder: Path) -> Path:
    from features.render.api import next_render_dir  # noqa: PLC0415 - loaded on use

    return next_render_dir(folder)


def plan(
    *,
    project: str,
    project_path: Path,
    user: str,
    seq: str = "",
    shot: str = "",
    usd: str = "",
    renderer: str = "karma",
    frame_start: object = None,
    frame_end: object = None,
    chunk_size: object = None,
    priority: object = None,
    freeze: bool = True,
    dry: bool = False,
) -> tuple[DispatchJob, dict[str, Any]]:
    """The job and what it renders (usd, output folder, frames, warnings)."""
    from features.dispatcher import api  # noqa: PLC0415 - the door imports this module
    from features.render import api as render_api  # noqa: PLC0415 - loaded on use

    renderer = (renderer or "karma").strip().lower()
    if renderer not in RENDERERS:
        raise DispatchError(f"renderer `{renderer}` inconnu ({', '.join(RENDERERS)})")
    cfg = api.effective_config(project_path)
    src = _source(project_path, user, seq, shot, usd, renderer, freeze, dry)
    rng = src["range"]
    start = int(cast("str", frame_start)) if frame_start not in (None, "") else (rng[0] if rng else None)
    end = int(cast("str", frame_end)) if frame_end not in (None, "") else (rng[1] if rng else None)
    if start is None or end is None:
        raise DispatchError("Plage de frames inconnue : renseigne frame_start et frame_end")
    size = int(cast("str", chunk_size)) if chunk_size not in (None, "", 0) else int(cfg["chunk_size"])
    try:
        chunks = render_api.chunk_frames(start, end, size)
    except render_api.JobValidationError as exc:
        raise DispatchError(str(exc)) from None
    out_dir = _next_dir(src["folder"])
    usd_seen = api.farm_path(src["usd"], project_path, project)
    output = api.farm_path(out_dir / f"{src['name']}.$F4.exr", project_path, project)
    engine = (
        ["--settings", src["settings"]] if src["settings"] else ["--renderer", render_api.RENDERER_DELEGATES[renderer]]
    )
    tasks: list[Any] = []
    for first, last in chunks:
        args: list[object] = [
            *engine,
            "--frame",
            str(first),
            "--frame-count",
            str(last - first + 1),
            "--frame-inc",
            "1",
            "--make-output-path",
            "--output",
            output,
            usd_seen,
        ]
        tasks.append(api.task(f"frames {first}-{last}", "husk", args))
    service = ""
    if cfg["backend"] == "tractor":  # blade selection per renderer, from render.json
        settings = render_api.effective_render_settings(project)
        service = cast("str", settings["service_karma" if renderer == "karma" else "service_renderman"])
    job = DispatchJob(
        title=f"{project} {src['name']} {out_dir.name}",
        user=user,
        project=project,
        tasks=tasks,
        service=service,
        priority=int(cast("str", priority)) if priority not in (None, "") else int(cfg["priority"]),
        metadata={
            "entity": src["name"],
            "output": str(out_dir).replace("\\", "/"),
            "frozen": "1" if src["frozen"] else "0",
        },
        record_dir=str(out_dir / "_job"),
    )
    info = {
        "usd": src["usd"],
        "output": str(out_dir),
        "frames": [start, end],
        "frozen": src["frozen"],
        "warnings": list(src["warnings"]),
        "backend": cfg["backend"],
        "tasks": len(tasks),
    }
    return job, info

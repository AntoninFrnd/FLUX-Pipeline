# mari_export.py — publish Mari channels into FLUX (V6 B7).
#
# Level 2: FLUX tells the in-app Mari bridge to export the current geo's channels to
# a temp dir, then ingests each map under FLUX naming and optionally conforms it to
# .tx (same texture pipeline as Substance Painter). The ingest + conform reuse the
# existing, tested pieces; only the bridge export is Mari-specific.

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any, cast

from flux_naming.constants import DEFAULT_VARIANT
from flux_runtime.logs import get_logger

log = get_logger(__name__)


def publish_mari(
    project: str,
    asset: dict[str, Any],
    variant: str = DEFAULT_VARIANT,
    file_format: str = "tif",
    conform_tx: bool = False,
    description: str = "",
    user: str = "unknown",
    channels: list[str] | None = None,
    channel_params: dict[str, dict[str, Any]] | None = None,
    tx_only: bool = False,
) -> dict[str, Any]:
    """Export Mari channels and ingest them into FLUX as tasks of *asset* ({type, name,
    step}), one publish per channel (the channel's map is the task).

    Mari writes each channel losslessly (tif 8 bits, exr float: faster than png too);
    FLUX then writes each map in its own format / bit depth / size (*channel_params*
    {channel: {"format", "bit_depth", "size"}}, missing = *file_format* at the channel's
    own depth and size)."""
    from core.paths import get_project_path  # noqa: PLC0415  loaded on use

    from dcc.mari.client import mari_client  # noqa: PLC0415  loaded on use

    project_path = get_project_path(project)
    if not project_path.exists():
        return {"ok": False, "error": f"Projet introuvable : {project}"}

    log.info("Mari publish: project=%s %s -> asking the bridge to export", project, asset)
    export_dir = Path(tempfile.mkdtemp(prefix="flux_mari_"))
    # Each channel's own format: Mari writes it directly when it holds the channel's
    # depth, FLUX then keeps the file as is (no re-encode of every tile).
    params = channel_params or {}
    formats = {"*": file_format}
    for c, p in params.items():
        if p.get("format"):
            formats[c] = str(p.get("format"))
    sizes: dict[str, int] = {}
    for c, p in params.items():
        size = str(p.get("size") or "")
        if size.isdigit():
            sizes[c] = int(p["size"])
    t0 = time.monotonic()
    result = mari_client.export(str(export_dir), "auto", channels or None, formats, sizes)
    timings = [
        f"export Mari {time.monotonic() - t0:.0f} s" + (" (nodes FLUX Export)" if result.get("mode") == "nodes" else "")
    ]
    if not result.get("ok"):
        log.warning("Mari export failed: %s", result.get("error"))
        return {"ok": False, "error": result.get("error", "Mari export failed")}

    from dcc.substance_painter.substance_export import (  # noqa: PLC0415  loaded on use
        _exported_files,  # pyright: ignore[reportPrivateUsage]
    )
    from dcc.texture_publish import conform_published, convert_to_tx, publish_maps  # noqa: PLC0415  loaded on use

    files = [f for f in _exported_files(export_dir, result.get("files", [])) if "$UDIM" not in f.name]
    if not files:
        return {"ok": False, "error": _nothing_to_publish(result)}

    from dcc.texture_convert import convert_maps  # noqa: PLC0415  loaded on use

    conv_dir = Path(tempfile.mkdtemp(prefix="flux_mari_maps_"))
    t0 = time.monotonic()
    files, conv_warnings = convert_maps(files, conv_dir, params, file_format, key_of=lambda f: f.name.split(".")[0])
    timings.append(f"conversion {time.monotonic() - t0:.0f} s")
    if not files:
        return {"ok": False, "error": "Aucune map convertie : " + " ; ".join(conv_warnings[:3])}

    if tx_only:
        t0 = time.monotonic()
        files, tx_warnings = convert_to_tx(files, "Mari")
        conv_warnings += tx_warnings
        timings.append(f".tx {time.monotonic() - t0:.0f} s")
    t0 = time.monotonic()
    published, warnings = publish_maps(
        files, project_path, project, asset, variant, description, user, whole_name=True, soft="mari"
    )
    warnings = [f"Mari : {e}" for e in cast("list[object]", result.get("errors") or [])] + conv_warnings + warnings
    for w in warnings:
        log.warning("Mari publish: %s", w)
    timings.append(f"copie {time.monotonic() - t0:.0f} s")
    t0 = time.monotonic()
    tx_paths = conform_published(published, "Mari") if (conform_tx and published and not tx_only) else []
    if tx_only:
        tx_paths = published
    elif conform_tx:
        timings.append(f".tx {time.monotonic() - t0:.0f} s")
    log.info("Mari publish timings (%d file(s)): %s", len(files), ", ".join(timings))

    if not published:
        return {"ok": False, "error": "No Mari channel could be published"}
    return {
        "ok": True,
        "published": published,
        "tx": tx_paths or None,
        "warnings": warnings,
        "timings": ", ".join(timings),
    }


def _nothing_to_publish(result: dict[str, Any]) -> str:
    """Why Mari gave no map. A file still named $UDIM comes from an object without UVs, which Mari paints in Ptex."""
    if result.get("files"):
        return "L'objet courant de Mari n'a pas d'UV (Ptex), donc pas de tuiles à publier : importe-le avec ses UV"
    return "L'objet courant de Mari n'a aucun channel : choisis dans Mari l'objet que tu peins"

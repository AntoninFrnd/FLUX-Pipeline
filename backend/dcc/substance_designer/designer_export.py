# designer_export.py — publish Substance 3D Designer outputs into FLUX.
#
# Same flow as Painter (substance_painter/substance_export.py): FLUX tells the in-app
# bridge to export into a temp dir, then ingests what was written under FLUX naming:
#   - the maps of each graph -> {project}_{type}_{name}_{step}_{map}_{variant}, one
#     publish per map (texture_publish.publish_maps, canonical tokens bcol / norm /
#     rough...), optionally conformed to .tx;
#   - the cooked .sbsar      -> {project}_{type}_{name}_{step}_sbsar_{variant};
#   - the source .sbs        -> {project}_{type}_{name}_{step}_sbs_{variant}.
# Several graphs (or packages) in one publish: each gets its own name in its variant so
# two materials never land on the same map.
#
# build_export_config / variant_for are pure and unit-tested; the bridge call and the
# publishers are the existing, already-tested pieces.

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from flux_naming.constants import DEFAULT_VARIANT
from flux_naming.naming import format_token
from flux_runtime.logs import get_logger

log = get_logger(__name__)


def build_export_config(
    export_path: str | Path,
    graphs: list[dict[str, Any]] | None,
    file_format: str = "png",
    size: int | None = None,
    bit_depth: str | None = None,
    maps: bool = True,
    sbsar: bool = False,
    sbs: bool = False,
) -> dict[str, Any]:
    """Return the bridge export config (pure, testable structure).

    *graphs*: [{"package": .sbs path, "graph": identifier, "outputs": [ids] | None}]
    (outputs None = all of them, [] = none: only its .sbsar / .sbs), None / [] = the
    graph open in Designer. *size*: output width in pixels (the
    graph's $outputsize), None = the graph's own size. *bit_depth*: 8 / 16 / 16f /
    32f (the graph's $format), None = the graph's own format."""
    wanted: list[dict[str, Any]] = []
    for g in graphs or []:
        if not g.get("graph"):
            continue
        outputs = list(g["outputs"]) if g.get("outputs") is not None else None
        wanted.append({"package": str(g.get("package") or ""), "graph": str(g["graph"]), "outputs": outputs})
    return {
        "exportPath": str(export_path).replace("\\", "/"),
        "graphs": wanted,
        "fileFormat": file_format.lstrip("."),
        "size": int(size) if size else None,
        "bitDepth": bit_depth or None,
        "maps": bool(maps),
        "sbsar": bool(sbsar),
        "sbs": bool(sbs),
    }


def variant_for(variant: str, item: str, several: bool) -> str:
    """Variant of one graph / package: the artist's variant, plus the item's own name
    when the publish holds several of them (two materials, two bcol). The default
    variant gives way to the item name ("main" + "Rock_Mossy" -> "rockMossy")."""
    variant = format_token(variant or "") or DEFAULT_VARIANT
    if not (several and format_token(item)):
        return variant
    return format_token(item if variant == DEFAULT_VARIANT else f"{variant} {item}")


def publish_designer(
    project: str,
    asset: dict[str, Any],
    variant: str = DEFAULT_VARIANT,
    graphs: list[dict[str, Any]] | None = None,
    file_format: str = "png",
    size: int | None = None,
    bit_depth: str | None = None,
    maps: bool = True,
    sbsar: bool = False,
    sbs: bool = False,
    conform_tx: bool = False,
    description: str = "",
    user: str = "unknown",
    tx_only: bool = False,
) -> dict[str, Any]:
    """Export Designer maps / .sbsar / .sbs and ingest them into FLUX.

    Returns {ok, published:[paths], tx:[paths], warnings} or {ok: False, error}."""
    from core.paths import get_project_path  # noqa: PLC0415  loaded on use

    from dcc.substance_designer.client import designer_client  # noqa: PLC0415  loaded on use

    if not (maps or sbsar or sbs):
        return {"ok": False, "error": "Rien a publier : coche les maps, le .sbsar ou le .sbs"}
    project_path = get_project_path(project)
    if not project_path.exists():
        return {"ok": False, "error": f"Projet introuvable : {project}"}

    log.info("Designer publish: project=%s %s -> asking the bridge to export", project, asset)
    export_dir = Path(tempfile.mkdtemp(prefix="flux_designer_"))
    config = build_export_config(export_dir, graphs, file_format, size, bit_depth, maps, sbsar, sbs)
    result = designer_client.export(config)
    if not result.get("ok"):
        log.warning("Designer export failed: %s", result.get("error"))
        return {"ok": False, "error": result.get("error", "Designer export failed")}

    from features.publisher.api import PublishError, publish_file  # noqa: PLC0415  loaded on use

    from dcc.texture_publish import convert_to_tx, publish_maps, texture_target  # noqa: PLC0415  loaded on use

    warnings: list[str] = list(result.get("warnings") or [])
    published: list[str] = []
    tx_paths: list[str] = []

    # Maps: one sub folder per graph (<export>/<graph>/<graph>_<output>.<ext>).
    graph_dirs = sorted(d for d in export_dir.iterdir() if d.is_dir())
    for gdir in graph_dirs:
        files = sorted(p for p in gdir.iterdir() if p.is_file())
        if not files:
            continue
        if tx_only:
            files, tx_warns = convert_to_tx(files, "Designer")
            warnings.extend(f"{gdir.name} : {w}" for w in tx_warns)
        done, warns = publish_maps(
            files,
            project_path,
            project,
            asset,
            variant_for(variant, gdir.name, len(graph_dirs) > 1),
            description,
            user,
            soft="designer",
        )
        published.extend(done)
        warnings.extend(f"{gdir.name} : {w}" for w in warns)
        if tx_only:
            tx_paths.extend(done)
        elif conform_tx and done:
            from dcc.substance_painter.substance_export import (  # noqa: PLC0415  loaded on use
                _conform_published,  # pyright: ignore[reportPrivateUsage]
            )

            tx_paths.extend(_conform_published(done, "Designer"))

    # .sbsar / .sbs: one publish per package file.
    pkg_files: list[Path] = []
    for p in sorted(export_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in (".sbsar", ".sbs"):
            pkg_files.append(p)
    for kind in (".sbsar", ".sbs"):
        of_kind = [p for p in pkg_files if p.suffix.lower() == kind]
        for f in of_kind:
            target = texture_target(project, asset, kind[1:], variant_for(variant, f.stem, len(of_kind) > 1))
            try:
                dest = publish_file(f, project_path, description, user, project, target, soft="designer")
            except PublishError as exc:
                warnings.append(str(exc))
                continue
            if dest is None:
                warnings.append(f"{f.name} non publie (nom FLUX invalide ?)")
                continue
            published.append(str(dest))

    for w in warnings:
        log.warning("Designer publish: %s", w)
    if not published:
        return {
            "ok": False,
            "error": "Aucune sortie Designer n'a pu etre publiee" + (f" : {'; '.join(warnings)}" if warnings else ""),
        }
    return {"ok": True, "published": published, "tx": tx_paths or None, "warnings": warnings}

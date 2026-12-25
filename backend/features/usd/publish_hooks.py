# publish_hooks.py — what happens right after a USD publish lands on disk.
#
# One place for every writer (copy publish, direct writer, light export) so a USD
# publish always gets the same treatment (ADR 0019):
#   0. contract check of the version (USD strategy R3, warn only, modif_logs.json);
#   1. purpose=proxy geometry beside the IMMUTABLE version (opt-in), so the asset can
#      reference it instead of the raw render mesh;
#   2. the asset, the decor or the shots that read this publish are assembled again;
#   3. what did not follow is written in the note of the version, for the artist.
# Never raises: a publish that reached disk must not fail afterwards.

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.logger import get_logger
from flux_naming.naming import parse_filename

if TYPE_CHECKING:
    from flux_usd import BuildReport

log = get_logger("usd.publish_hooks")

USD_EXTS = (".usd", ".usda", ".usdc")


def proxy_sibling(version_path: Path) -> Path:
    """Where the proxy layer of *version_path* lives (``<name>.proxy.usda``)."""
    return Path(version_path).with_suffix(".proxy.usda")


def usable_proxy(version_path: Path) -> Path | None:
    """The proxy layer of *version_path* when it is a real one (a default prim), else None.

    A failed run used to leave an empty ``.proxy.usda``: referencing it composed nothing,
    so a stub must never win over the publish itself.
    """
    proxy = proxy_sibling(version_path)
    if not proxy.is_file():
        return None
    try:
        from pxr import Sdf

        layer = Sdf.Layer.FindOrOpen(str(proxy))
    except Exception:  # noqa: BLE001 - unreadable = unusable
        return None
    return proxy if layer is not None and layer.defaultPrim else None


def generate_proxy_layer(version_path: Path | None) -> tuple[str | None, str]:
    """Author the purpose=proxy layer of a published version when the flag is on.

    The proxy sublayers its source, so whoever references the proxy layer gets the
    render meshes AND their decimated proxies. Returns its path or None, and why it
    failed, empty when nothing went wrong. Never raises.
    """
    from features.usd.proxy import is_usd_asset
    from flux_actions.switch import proxy_usd_enabled, proxy_usd_reduction

    if version_path is None or not Path(version_path).is_file():
        return None, ""
    if not proxy_usd_enabled() or not is_usd_asset(version_path):
        return None, ""
    try:
        from flux_actions.runner import run_generate_proxy_action

        result = run_generate_proxy_action(Path(version_path), target_reduction=proxy_usd_reduction())
    except Exception as exc:  # noqa: BLE001 - a proxy failure never breaks a publish
        # A rig, an anim or a shot layer has no render mesh: nothing to proxy, not a
        # failure worth a traceback.
        if "no render mesh" in str(exc).lower():
            log.debug("USD proxy skipped (no render mesh): %s", Path(version_path).name)
            return None, ""
        log.exception("USD proxy failed for %s", version_path)
        return None, _reason(exc)
    if result is None:
        return None, "the proxy action did not finish"
    if result.get("status") != "converted":
        return None, ""
    log.info(
        "USD proxy: %s -> %s (%s tris -> %s)",
        Path(version_path).name,
        result.get("proxy_path"),
        result.get("tris_in"),
        result.get("tris_out"),
    )
    return result.get("proxy_path"), ""


def _reason(exc: Exception) -> str:
    """What *exc* says, or its name when it says nothing: the artist always gets a reason."""
    return str(exc) or type(exc).__name__


def _has_render_geometry(base: str) -> bool:
    """False for a publish whose department never carries render meshes (look, rig,
    anim clip): the proxy run would only fail. Unknown names keep the proxy run."""
    from features.usd_export.departments import contribution, is_motion_only

    contrib = contribution(base)
    if contrib is None:
        return True
    if is_motion_only(contrib):
        return False
    if contrib["kind"] == "shot" and contrib["step"] in ("anim", "cfx", "light", "layout"):
        return False  # motion, lights, cameras: the proxy would duplicate the assets
    return not (contrib["kind"] == "asset" and contrib["department"] in ("look", "rig", "groom"))


def check_publish(dest_folder: Path, base: str, version_path: Path | None, *, user: str = "") -> list[dict]:
    """USD contract check of the published version (USD strategy R3), warn only.

    Findings are logged and appended to the folder's modif_logs.json (visible in the
    Folder Manager file log). Returns them as [{"level", "msg", "prim"}]. Never raises.
    """
    if version_path is None or not Path(version_path).is_file():
        return []
    try:
        from features.usd_assembler.validate.publish_check import check_published_usd

        issues = check_published_usd(version_path, base)
    except Exception as exc:  # noqa: BLE001 - a check never breaks a publish
        log.warning("USD publish check skipped for %s: %s", base, exc)
        return []
    if not issues:
        return []
    for issue in issues:
        log.warning("USD check %s: %s%s", base, issue.msg, f" [{issue.prim}]" if issue.prim else "")
    match = re.search(r"_(v\d{3,})", Path(version_path).name) or re.search(
        r"_(v\d{3,})", Path(version_path).parent.name
    )
    try:
        from core.publish_store.modif_log import append_log

        summary = " ; ".join(i.msg for i in issues[:3]) + (" ..." if len(issues) > 3 else "")
        append_log(
            Path(dest_folder),
            base,
            match.group(1) if match else "",
            f"controle USD : {len(issues)} avertissement(s) : {summary}",
            user or "flux",
        )
    except Exception as exc:  # noqa: BLE001
        log.debug("USD check log not written for %s: %s", base, exc)
    return [{"level": i.level, "msg": i.msg, "prim": i.prim} for i in issues]


def after_usd_publish(
    dest_folder: Path, base: str, ext: str, version_path: Path | None, *, user: str = ""
) -> dict[str, Any]:
    """Everything that follows a USD publish, each step whatever happened to the others.

    {"issues", "proxy", "proxy_problem", "asset", "asset_problem"}: "asset" is the BuildReport of what reads this
    publish, the asset, the decor or the shots. None when nothing reads it or when the assembly failed. A problem is
    empty when nothing went wrong.
    """
    out: dict[str, Any] = {"issues": [], "proxy": None, "proxy_problem": "", "asset": None, "asset_problem": ""}
    if not str(ext).lower().endswith(USD_EXTS):
        _say_unread(dest_folder, base, ext, version_path, user)
        return out
    out["issues"] = check_publish(dest_folder, base, version_path, user=user)
    if _has_render_geometry(base):
        out["proxy"], out["proxy_problem"] = generate_proxy_layer(version_path)
    out["asset"], out["asset_problem"] = follow_publish(dest_folder, base)
    _say_not_followed(dest_folder, base, version_path, out["asset"], out["asset_problem"], user)
    _mark_outside(dest_folder, base, version_path)
    return out


def follow_publish(folder: Path, base: str) -> tuple[BuildReport | None, str]:
    """Assemble again what reads *base*, published in *folder*: its live version has moved.

    The report, or None and why there is none; no reason when nothing reads *base*. Never raises.
    """
    try:
        # Heavy: it loads pxr, which some machines do not have.
        from features.usd.reassembly import refresh_readers
    except ImportError as exc:
        return None, f"USD is not available: {exc}"
    return refresh_readers(folder, base)


def _mark_outside(folder: Path, base: str, version_path: Path | None) -> None:
    """Mark the version that touches things outside its department; the publish stands whatever happens here."""
    if version_path is None:
        return
    from core.publish_store.modif_log import mark_outside

    try:
        # Heavy: it loads pxr, which some machines do not have.
        from features.usd.outside_department import find_outside_edits

        outside = find_outside_edits(Path(folder), base, Path(version_path))
        if outside:
            mark_outside(Path(folder), base, Path(version_path).parent.name, outside)
    except Exception as exc:  # noqa: BLE001 - a file that pxr cannot read is still published
        log.warning("Department edits of %s not read: %s", base, exc)


def _say_not_followed(
    folder: Path, base: str, version_path: Path | None, report: BuildReport | None, problem: str, user: str
) -> None:
    """Write in the note of the version why the asset or the shot does not show it."""
    if report is None and not problem:
        return
    from features.usd.reassembly import not_followed

    reasons = not_followed(report, problem)
    if reasons:
        _add_note(folder, base, version_path, f"assemblage USD : {' ; '.join(reasons)}", user)


def _say_unread(folder: Path, base: str, ext: str, version_path: Path | None, user: str) -> None:
    """An alembic of a shot is a good publish for Maya and Houdini, but the USD shot does not read it."""
    slots = parse_filename(base)
    if str(ext).lower() == ".abc" and slots is not None and slots["is_shot"]:
        _add_note(
            folder,
            base,
            version_path,
            "le plan USD ne lit pas l'alembic : publier aussi en .usd pour le voir dans le plan",
            user,
        )


def _add_note(folder: Path, base: str, version_path: Path | None, text: str, user: str) -> None:
    from core.publish_store.modif_log import append_log

    version = Path(version_path).parent.name if version_path else ""
    try:
        append_log(Path(folder), base, version, text, user or "flux")
    except OSError as exc:
        log.warning("Note of %s not written: %s", base, exc)

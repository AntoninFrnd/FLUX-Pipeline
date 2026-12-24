# publish_hooks.py — what happens right after a USD publish lands on disk.
#
# One place for every writer (copy publish, direct writer, light export) so a USD
# publish always gets the same treatment (ADR 0019):
#   0. contract check of the version (USD strategy R3, warn only, modif_logs.json);
#   1. purpose=proxy geometry beside the IMMUTABLE version (opt-in), so the asset can
#      reference it instead of the raw render mesh;
#   2. the asset is assembled again from the live files of its departments;
#   3. a shot department publish regenerates the shot stage (ADR 0020).
# Never raises: a publish that reached disk must not fail afterwards.

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.logger import get_logger
from core.project_setup import is_project_root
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
    except Exception:           # noqa: BLE001 - unreadable = unusable
        return None
    return proxy if layer is not None and layer.defaultPrim else None


def generate_proxy_layer(version_path: Path | None) -> str | None:
    """Author the purpose=proxy layer of a published version when the flag is on.

    The proxy sublayers its source, so whoever references the proxy layer gets the
    render meshes AND their decimated proxies. Returns its path, or None.
    """
    from features.usd.proxy import is_usd_asset
    from flux_actions.switch import proxy_usd_enabled, proxy_usd_reduction

    if version_path is None or not Path(version_path).is_file():
        return None
    if not proxy_usd_enabled() or not is_usd_asset(version_path):
        return None
    try:
        from flux_actions.runner import run_generate_proxy_action

        result = run_generate_proxy_action(Path(version_path),
                                           target_reduction=proxy_usd_reduction())
    except Exception as exc:    # noqa: BLE001 - a proxy failure never breaks a publish
        # A rig, an anim or a shot layer has no render mesh: nothing to proxy, not a
        # failure worth a traceback.
        if "no render mesh" in str(exc).lower():
            log.debug("USD proxy skipped (no render mesh): %s", Path(version_path).name)
        else:
            log.exception("USD proxy failed for %s", version_path)
        return None
    if not result or result.get("status") != "converted":
        return None
    log.info("USD proxy: %s -> %s (%s tris -> %s)", Path(version_path).name,
             result.get("proxy_path"), result.get("tris_in"), result.get("tris_out"))
    return result.get("proxy_path")


def _has_render_geometry(base: str) -> bool:
    """False for a publish whose department never carries render meshes (look, rig,
    anim clip): the proxy run would only fail. Unknown names keep the proxy run."""
    from features.usd_export.departments import contribution, is_motion_only

    contrib = contribution(base)
    if contrib is None:
        return True
    if is_motion_only(contrib):
        return False
    if contrib["kind"] == "shot" and contrib["step"] in ("crowd", "light", "layout"):
        return False    # references, lights, cameras: the proxy would duplicate the assets
    return not (contrib["kind"] == "asset" and contrib["department"] in ("look", "rig"))


def check_publish(dest_folder: Path, base: str, version_path: Path | None,
                  *, user: str = "") -> list[dict]:
    """USD contract check of the published version (USD strategy R3), warn only.

    Findings are logged and appended to the folder's modif_logs.json (visible in the
    Folder Manager file log). Returns them as [{"level", "msg", "prim"}]. Never raises.
    """
    if version_path is None or not Path(version_path).is_file():
        return []
    try:
        from features.usd_assembler.validate.publish_check import check_published_usd

        issues = check_published_usd(version_path, base)
    except Exception as exc:    # noqa: BLE001 - a check never breaks a publish
        log.warning("USD publish check skipped for %s: %s", base, exc)
        return []
    if not issues:
        return []
    for issue in issues:
        log.warning("USD check %s: %s%s", base, issue.msg, f" [{issue.prim}]" if issue.prim else "")
    match = re.search(r"_(v\d{3,})", Path(version_path).name) or re.search(
        r"_(v\d{3,})", Path(version_path).parent.name)
    try:
        from core.publish_store.modif_log import append_log

        summary = " ; ".join(i.msg for i in issues[:3]) + (" ..." if len(issues) > 3 else "")
        append_log(Path(dest_folder), base, match.group(1) if match else "",
                   f"controle USD : {len(issues)} avertissement(s) : {summary}", user or "flux")
    except Exception as exc:    # noqa: BLE001
        log.debug("USD check log not written for %s: %s", base, exc)
    return [{"level": i.level, "msg": i.msg, "prim": i.prim} for i in issues]


def after_usd_publish(
    dest_folder: Path, base: str, ext: str, version_path: Path | None, *, user: str = ""
) -> dict[str, Any]:
    """Everything that follows a USD publish: {"issues", "proxy", "asset", "asset_problem", "component", "shot"}.

    "asset" is the BuildReport of the assembled asset, None when there is none or when it failed: "asset_problem" then
    says why.
    """
    out: dict[str, Any] = {
        "issues": [], "proxy": None, "asset": None, "asset_problem": "", "component": None, "shot": None,
    }
    if str(ext).lower() not in USD_EXTS:
        return out
    out["issues"] = check_publish(dest_folder, base, version_path, user=user)
    try:
        if _has_render_geometry(base):
            out["proxy"] = generate_proxy_layer(version_path)
        out["asset"], out["asset_problem"] = refresh_asset(dest_folder, base)
        # Decors, shots and the library still read the previous component.
        from features.usd_assembler.component_auto import refresh_from_publish_folder

        out["component"] = refresh_from_publish_folder(dest_folder, base, ext, user=user)
        # A shot department (LAYOUT, ANIM, CFX, FX, LIGHT) regenerates the shot stage (ADR 0020).
        from features.usd_assembler.shot_stage import refresh_from_publish_folder as refresh_shot

        out["shot"] = refresh_shot(dest_folder, base, ext, user=user)
    except Exception as exc:    # noqa: BLE001 - defensive: both halves already guard
        log.warning("USD publish hook failed for %s: %s", base, exc)
    return out


def refresh_asset(folder: Path, base: str) -> tuple[BuildReport | None, str]:
    """Assemble again the asset whose department *base* is published in *folder*: its live version has moved.

    The report, or None and why there is none; no reason when *base* is not a department of an asset. Never raises:
    the change that asked for it already stands.
    """
    slots = parse_filename(base)
    if slots is None or slots["is_shot"]:
        return None, ""
    project = next(filter(is_project_root, Path(folder).resolve().parents), None)
    if project is None:
        return None, f"no project above {folder}"

    try:
        # Heavy: they load pxr, which some machines do not have.
        from features.usd.asset_component import assemble_asset
        from features.usd.department_versions import STEPS
        from flux_usd import UsdFileError
    except ImportError as exc:
        return None, f"USD is not available: {exc}"

    if slots["step"] not in STEPS.values():
        return None, ""
    try:
        return assemble_asset(project, slots["name"]), ""
    except (UsdFileError, ValueError) as exc:
        log.warning("%s not assembled: %s", slots["name"], exc)
        return None, str(exc)

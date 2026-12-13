# shot_anim.py — the animations a FLUX Anim node can apply (2026-09-18, layout ADR 0097).
#
# A shot animation is the motion of one character: shot step anim, the character in the
# task slot (dingo, dingo2 = a second dingo), its variants block / spline / polish...
# (features/usd_export/departments.is_motion_only). An asset clip is an asset step anim
# publish (the clip in the task slot). Both live in {entity}/{step}/{task}/{variant}/
# with their vNNN/ folders and last/ pointer. The LOP "FLUX Anim" HDA lists them by
# tokens and references the chosen one onto the character's prim.

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.logger import get_logger
from flux_naming.naming import project_token

log = get_logger("importer.shot_anim")

_USD_EXTS = (".usd", ".usda", ".usdc")


def _publishes(folder: Path, base: str) -> tuple[str, dict[str, str]]:
    """(last/ file or "", {vNNN: root file}) of the USD publish *base* in its {variant}
    *folder*. A version is ``vNNN/<base>.usd*`` (layered) or ``vNNN/<base>_vNNN.usd*``."""
    from core.publish_store import last_pointer as lp
    from core.publish_store.publish_layout import version_dirs

    last = next((str(p) for e in _USD_EXTS if (p := lp.last_path(folder, base, e)).is_file()), "")
    versions = {}
    for _n, d in version_dirs(folder):
        hit = next((p for e in _USD_EXTS for p in (d / f"{base}{e}", d / f"{base}_{d.name}{e}")
                    if p.is_file()), None)
        if hit is not None:
            versions[d.name] = str(hit)
    return last, versions


def _variant_folders(step_dir: Path):
    """(task, variant, folder) of every {task}/{variant} folder under *step_dir*."""
    from flux_naming.constants import RESERVED_DIRS

    if not step_dir.is_dir():
        return
    for task_dir in sorted(p for p in step_dir.iterdir() if p.is_dir() and p.name not in RESERVED_DIRS):
        for var_dir in sorted(p for p in task_dir.iterdir() if p.is_dir() and p.name not in RESERVED_DIRS):
            yield task_dir.name, var_dir.name, var_dir


def _scan(step_dir: Path, toks: dict, accept) -> list[dict]:
    """Published USD of every {task}/{variant} folder of *step_dir*; *accept(base, task,
    variant)* -> the item fields, or None to skip."""
    from flux_naming.naming import build_filename, get_base_name

    items = []
    for task, variant, folder in _variant_folders(step_dir):
        base = get_base_name(build_filename({**toks, "task": task, "variant": variant}))
        fields = accept(base, task, variant)
        if fields is None:
            continue
        last, versions = _publishes(folder, base)
        if last or versions:
            items.append({**fields, "base": base, "variant": variant, "last": last, "versions": versions})
    return items


def list_shot_anims(project_path: str | Path) -> list[dict[str, Any]]:
    """Every published shot animation of the project.

    Returns [{"seq", "shot", "step", "character", "name", "base", "variant", "last",
    "versions": {"vNNN": root file}}], sorted by seq / shot / character / variant.
    ``character`` is the task (dingo2), ``name`` the asset it animates (dingo), ``last``
    the last/ pointer file ("" when only versions exist).
    """
    from core.tokens_store import load_tokens
    from features.usd_export.departments import (
        SHOT_MOTION_STEPS, character_name, contribution, is_motion_only,
    )
    from flux_naming import layout
    from flux_naming.tokens import ep_of_seq

    project = Path(project_path)
    tokens = load_tokens(project) or {}
    items = []
    for key in sorted(tokens.get("shot") or {}):
        seq, _, shot = str(key).partition("/")
        if not (seq and shot):
            continue
        ep = ep_of_seq(tokens, seq)
        for step in sorted(SHOT_MOTION_STEPS):
            toks = {"is_shot": True, "project": project_token(project), "ep": ep, "seq": seq, "shot": shot,
                    "step": step}

            def _accept(base: str, task: str, _variant: str):
                contrib = contribution(base)
                if not is_motion_only(contrib) or contrib["kind"] != "shot":
                    return None
                return {"kind": "shot", "seq": seq, "shot": shot, "step": step, "character": task,
                        "name": character_name(contrib, project)}

            items += _scan(layout.shot_root(project, seq, shot, ep) / step, toks, _accept)
    return sorted(items, key=lambda i: (i["seq"], i["shot"], i["character"], i["variant"]))


def list_asset_clips(project_path: str | Path) -> list[dict[str, Any]]:
    """Every published asset animation clip (asset step anim, ADR 0019 A6).

    Returns [{"kind": "clip", "type", "name", "character", "clip", "base", "variant",
    "last", "versions"}], sorted by name / clip / variant. ``clip`` is the task,
    ``character`` = ``name`` (the asset).
    """
    from core.tokens_store import load_tokens
    from features.usd_export.departments import CLIP_STEPS, contribution
    from flux_naming import layout

    project = Path(project_path)
    tokens = load_tokens(project) or {}
    items = []
    for name, type_ in sorted((tokens.get("name") or {}).items()):
        for step in sorted(CLIP_STEPS):
            toks = {"project": project_token(project), "type": type_, "name": name, "step": step}

            def _accept(base: str, task: str, _variant: str):
                contrib = contribution(base)
                if not contrib or contrib["kind"] != "clip":
                    return None
                return {"kind": "clip", "type": type_, "name": name, "character": name, "clip": task}

            items += _scan(layout.asset_root(project, type_, name) / step, toks, _accept)
    return sorted(items, key=lambda i: (i["name"], i["clip"], i["variant"]))

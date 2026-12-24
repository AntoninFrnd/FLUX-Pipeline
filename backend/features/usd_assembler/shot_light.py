# shot_light.py — the light rig of a shot, published from the sequence scene of Houdini.
#
# The FLUX Shot node of that scene ends with a Layer Break: the lights the lighter adds after it are new
# layers. Its "Publier le light rig du shot" button writes them (USD ROP, layers above the break stripped) to a
# temp file, then this module publishes that file as the step light of the shot, and the shot is assembled again.

from __future__ import annotations

import shutil
from pathlib import Path

from core.logger import get_logger
from features.usd.component_file import shot_tokens

log = get_logger("usd_assembler.shot_light")

LIGHT_STEP = "light"
LIGHT_EXT = ".usda"


def light_base(project_path: str | Path, seq: str, shot: str) -> str:
    """Publish base of the shot light rig: step light, its default task, variant main."""
    from core.tokens_store import load_tokens
    from flux_naming.naming import build_filename, get_base_name
    from flux_naming.tokens import default_task

    tokens = load_tokens(Path(project_path)) or {}
    return get_base_name(build_filename({**shot_tokens(Path(project_path), seq, shot), "is_shot": True,
                                         "step": LIGHT_STEP,
                                         "task": default_task(tokens, LIGHT_STEP, is_shot=True)}))


def _defines_prims(layer) -> bool:
    """True when the layer defines at least one prim (a light rig). A layer of "over"
    only edits lights published before: published alone, the new version would replace
    the old one and those lights would vanish from the shot."""
    from pxr import Sdf

    found = []

    def _visit(path):
        if not found and path.IsPrimPath():
            spec = layer.GetPrimAtPath(path)
            if spec is not None and spec.specifier == Sdf.SpecifierDef:
                found.append(path)

    layer.Traverse(Sdf.Path.absoluteRootPath, _visit)
    return bool(found)


def publish_shot_light(source: str | Path, project_path: str | Path, seq: str, shot: str, *,
                       user: str = "") -> dict:
    """Publish *source* (an exported light layer) as the shot's step light.

    Returns {"base", "version", "folder", "root", "live", "stage", "warnings"}. ValueError
    when the file is missing, holds only edits ("over") of existing lights, or the tokens
    cannot place the publish. Sublayers of the export (the shot above the Layer
    Break) are dropped from the published copy: they would loop the shot into itself.
    "stage" is empty when the shot does not show these lights.
    """
    from pxr import Sdf

    from flux_naming.naming import format_version
    from core.publish_store import live_pointer as lp
    from core.publish_store.modif_log import append_log
    from core.paths import ensure_dir
    from core.publish_store.resolve import resolve_publish_path
    from core.publish_store.publish_layout import (
        discard_rendered_version, reserve_version, sequence_folder,
    )
    from features.usd.publish_hooks import after_usd_publish
    from features.usd.reassembly import not_followed

    src = Path(source)
    if not src.is_file():
        raise ValueError(f"fichier de lumieres introuvable : {src}")
    layer = Sdf.Layer.FindOrOpen(str(src))
    if layer is None:
        raise ValueError(f"USD illisible : {src.name}")
    if not layer.rootPrims:
        raise ValueError("aucune lumiere a publier : ajoute les lumieres apres le node FLUX Shot")
    if not _defines_prims(layer):
        raise ValueError("le light rig ne contient que des modifications (over) de lumieres deja "
                         "publiees : publie-le, il remplacerait l'ancien et ces lumieres disparaitraient. "
                         "Cree ou duplique les lumieres apres le node FLUX Shot")
    warnings: list[str] = []

    project = Path(project_path)
    base = light_base(project, seq, shot)
    parent = resolve_publish_path(project, f"{base}{LIGHT_EXT}")
    if parent is None:
        raise ValueError(f"chemin de publish introuvable pour {base} (step light du shot)")
    ensure_dir(parent)
    ver = reserve_version(parent, base, LIGHT_EXT)
    folder = sequence_folder(parent, base, ver)
    folder.mkdir(parents=True, exist_ok=True)
    root = folder / f"{base}{LIGHT_EXT}"
    try:
        # Export (not copy) so a crate or an anonymous-layer file lands as clean usda.
        if not layer.Export(str(root)):
            shutil.copy2(src, root)
        published = Sdf.Layer.FindOrOpen(str(root))
        if published is not None and published.subLayerPaths:
            warnings.append(f"{len(published.subLayerPaths)} sublayer(s) retire(s) du light rig "
                            "(le shot au-dessus du Layer Break)")
            published.subLayerPaths = []
            published.Save()
    except Exception:
        discard_rendered_version(parent, base, LIGHT_EXT, ver, is_sequence=True)
        raise
    live = lp.write_live(parent, base, LIGHT_EXT, folder, ver, lp.MODE_LAYER, user=user,
                         layer_target=f"{folder.name}/{root.name}")
    version = format_version(ver)
    append_log(parent, base, version, "light rig du shot publie depuis la scene de sequence", user or "flux")
    hooked = after_usd_publish(parent, base, LIGHT_EXT, root, user=user)
    warnings += not_followed(hooked["asset"], hooked["asset_problem"])
    stage = "live" if hooked["asset"] is not None else ""
    log.info("Shot light %s %s -> %s (stage %s)", base, version, folder, stage or "not assembled")
    return {"base": base, "version": version, "folder": folder, "root": root, "live": live,
            "stage": stage, "warnings": warnings}


def list_stage_shots(project_path: str | Path) -> list[dict]:
    """Shots that are assembled, for the FLUX Shot node menus.

    [{"seq", "shot", "live", "versions", "files", "range", "fps"}]: an assembled shot has no version, the node
    offers `live` alone."""
    from core.publish_store.usd_pointer import read_usd_root_info
    from core.tokens_store import shot_keys
    from flux_naming import layout

    project = Path(project_path)
    out = []
    for seq, shot in shot_keys(project):
        file = layout.usd_entry_file(project, shot_tokens(project, seq, shot))
        if not file.is_file():
            continue
        info = read_usd_root_info(file)
        rng = ([int(info["startTimeCode"]), int(info["endTimeCode"])]
               if "startTimeCode" in info and "endTimeCode" in info else None)
        out.append({
            "seq": seq, "shot": shot, "live": str(file), "versions": [], "files": {}, "range": rng,
            "fps": float(info.get("framesPerSecond") or info.get("timeCodesPerSecond") or 24),
        })
    return out

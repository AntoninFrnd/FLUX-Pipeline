# shot_light.py — publish the light rigs of a shot and of a sequence (A5, layout ADR 0097).
#
# Shot: the FLUX Shot node of the Houdini sequence scene ends with a Layer Break: the
# lights the lighter adds after it are new layers. Its "Publier le light rig du shot"
# button writes them (USD ROP, layers above the break stripped) to a temp file, then this
# module publishes that file as the shot step light ({project}_sq{seq}_sh{shot}_light_
# {task}_main, vNNN/ + last/, ADR 0017) and the shot stage is regenerated (it sublayers
# the light publishes, ADR 0020).
# Sequence: the general rig of a sequence is the product light of the sequence,
# shots/[ep/]seq/usd/light/vNNN/<base>_vNNN.usda + last/, never written in place. Every
# shot stage of the sequence sublayers its last/ under its own layers ("sequence" role).

from __future__ import annotations

import shutil
from pathlib import Path

from core.logger import get_logger
from flux_naming.constants import PRODUCT_LIGHT
from flux_naming.naming import project_token

log = get_logger("usd_assembler.shot_light")

LIGHT_STEP = "light"
LIGHT_EXT = ".usda"


def light_base(project_path: str | Path, seq: str, shot: str) -> str:
    """Publish base of the shot light rig: step light, its default task, variant main."""
    from core.tokens_store import load_tokens
    from flux_naming.naming import build_filename, get_base_name
    from flux_naming.tokens import default_task

    from . import shot_stage as ss

    tokens = load_tokens(Path(project_path)) or {}
    return get_base_name(build_filename({**ss.shot_tokens(project_path, seq, shot), "is_shot": True,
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

    Returns {"base", "version", "folder", "root", "last", "stage", "warnings"}. ValueError
    when the file is missing, holds only edits ("over") of existing lights, or the tokens
    cannot place the publish. Sublayers of the export (the shot stage above the Layer
    Break) are dropped from the published copy: they would loop the stage into itself.
    """
    from pxr import Sdf

    from flux_naming.naming import format_version
    from core.publish_store import last_pointer as lp
    from core.publish_store.modif_log import append_log
    from core.paths import ensure_dir
    from core.publish_store.resolve import resolve_publish_path
    from core.publish_store.publish_layout import (
        discard_rendered_version, reserve_version, sequence_folder,
    )
    from features.usd.publish_hooks import after_usd_publish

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
                            "(le stage du shot au-dessus du Layer Break)")
            published.subLayerPaths = []
            published.Save()
    except Exception:
        discard_rendered_version(parent, base, LIGHT_EXT, ver, is_sequence=True)
        raise
    last = lp.write_last(parent, base, LIGHT_EXT, folder, ver, lp.MODE_LAYER, user=user,
                         layer_target=f"{folder.name}/{root.name}")
    version = format_version(ver)
    append_log(parent, base, version, "light rig du shot publie depuis la scene de sequence", user or "flux")
    hooked = after_usd_publish(parent, base, LIGHT_EXT, root, user=user)
    stage = (hooked.get("shot") or {}).get("version")
    log.info("Shot light %s %s -> %s (stage %s)", base, version, folder, stage or "unchanged")
    return {"base": base, "version": version, "folder": folder, "root": root, "last": last,
            "stage": stage, "warnings": warnings}


def list_stage_shots(project_path: str | Path) -> list[dict]:
    """Shots that have a stage, for the FLUX Shot node menus.

    [{"seq", "shot", "last", "versions", "files": {vNNN: entry}, "range", "fps"}]."""
    from core.publish_store.last_pointer import read_usd_root_info
    from core.tokens_store import shot_keys

    from . import shot_stage as ss

    project = Path(project_path)
    out = []
    for seq, shot in shot_keys(project):
        versions = ss.stage_versions(project, seq, shot)
        last = ss.last_file(project, seq, shot)
        if not versions or not last.is_file():
            continue
        info = read_usd_root_info(last)
        rng = ([int(info["startTimeCode"]), int(info["endTimeCode"])]
               if "startTimeCode" in info and "endTimeCode" in info else None)
        out.append({
            "seq": seq, "shot": shot, "last": str(last), "versions": versions,
            "files": {v: str(ss.version_entry(project, seq, shot, v)) for v in versions},
            "range": rng,
            "fps": float(info.get("framesPerSecond") or info.get("timeCodesPerSecond") or 24),
        })
    return out


# ── sequence light rig (FLUX Lighting node, 2026-09-25) ───────────────────

def _seq_tokens(project_path: str | Path, seq: str) -> dict:
    from core.tokens_store import load_tokens
    from flux_naming.tokens import ep_of_seq

    project = Path(project_path)
    return {"project": project_token(project), "ep": ep_of_seq(load_tokens(project) or {}, seq), "seq": seq}


def seq_light_base(project_path: str | Path, seq: str) -> str:
    from flux_naming.naming import build_product_filename, get_base_name

    return get_base_name(build_product_filename(_seq_tokens(project_path, seq), PRODUCT_LIGHT))


def seq_light_dir(project_path: str | Path, seq: str) -> Path:
    """``shots/[ep/]seq/usd/light``: the product folder (its vNNN/ and last/)."""
    from flux_naming import layout

    return layout.product_dir(Path(project_path), _seq_tokens(project_path, seq), PRODUCT_LIGHT)


def seq_light_last(project_path: str | Path, seq: str) -> Path:
    from core.publish_store import last_pointer as lp

    return lp.last_path(seq_light_dir(project_path, seq), seq_light_base(project_path, seq), LIGHT_EXT)


def seq_light_versions(project_path: str | Path, seq: str) -> dict[str, Path]:
    """{vNNN: rig file} of the published sequence light rig, ascending."""
    from core.publish_store.publish_layout import flat_version_path, version_dirs

    folder, base = seq_light_dir(project_path, seq), seq_light_base(project_path, seq)
    out = {}
    for n, d in version_dirs(folder):
        path = flat_version_path(folder, base, n, LIGHT_EXT)
        if path.is_file():
            out[d.name] = path
    return out


def list_sequences(project_path: str | Path) -> list[dict]:
    """Sequences of the project for the FLUX Lighting menus.

    [{"seq", "last" (published rig last/ or ""), "versions", "files" ({vNNN: rig file})}]."""
    from core.tokens_store import load_tokens

    project = Path(project_path)
    out = []
    for seq in sorted(((load_tokens(project) or {}).get("seq") or {})):
        files = seq_light_versions(project, seq)
        last = seq_light_last(project, seq)
        out.append({"seq": seq, "last": str(last) if last.is_file() else "", "versions": list(files),
                    "files": {v: str(p) for v, p in files.items()}})
    return out


def _flatten_rig(src: Path, base: str, previous: Path | None, dest: Path) -> list[str]:
    """Write *src* to *dest* as one flat layer. Sublayers that are the previously
    published rig (*base*) are FLATTENED in (edits of published lights keep the lights);
    any other sublayer (the shot stage above the Layer Break) is dropped."""
    from pxr import Sdf, Usd

    warnings: list[str] = []
    layer = Sdf.Layer.OpenAsAnonymous(str(src))
    keep, dropped = [], []
    for sub in list(layer.subLayerPaths):
        # Resolved even when absolute: a junction or a short 8.3 name must still match the rig.
        target = (src.parent / sub).resolve()
        # A rig file: last/<base>_last.usda or vNNN/<base>_vNNN.usda of the same product.
        is_rig = Path(sub).name.startswith(f"{base}_") and (
            previous is None or target == previous.resolve()
            or target.parent.parent == previous.resolve().parent.parent)
        (keep if is_rig else dropped).append(str(target).replace("\\", "/"))
    if dropped:
        warnings.append(f"{len(dropped)} sublayer(s) hors light rig retire(s) (stage au-dessus du Layer Break)")
    layer.subLayerPaths = keep
    flat = Usd.Stage.Open(layer).Flatten()
    flat.customLayerData = dict(flat.customLayerData, flux={"role": "sequence_light_rig"})
    if not flat.Export(str(dest)):
        raise ValueError(f"ecriture impossible : {dest}")
    return warnings


def publish_sequence_light(source: str | Path, project_path: str | Path, seq: str, *,
                           user: str = "") -> dict:
    """Publish *source* (layers after the FLUX Lighting node) as the sequence light rig,
    then regenerate the stages of the sequence's shots (they sublayer its last/).

    Returns {"base", "version", "folder", "root", "last", "stages": {shot: version|None},
    "warnings"}. ValueError when the file is missing or holds no light definition."""
    from pxr import Sdf

    from core.tokens_store import load_tokens
    from flux_naming.naming import format_version
    from flux_naming.tokens import shots_of_seq
    from core.publish_store import last_pointer as lp
    from core.publish_store.modif_log import append_log
    from core.publish_store.publish_layout import (
        discard_rendered_version, flat_version_path, reserve_version,
    )

    from . import shot_stage as ss

    src = Path(source)
    if not src.is_file():
        raise ValueError(f"fichier de lumieres introuvable : {src}")
    layer = Sdf.Layer.FindOrOpen(str(src))
    if layer is None:
        raise ValueError(f"USD illisible : {src.name}")
    project = Path(project_path)
    base = seq_light_base(project, seq)
    previous = seq_light_last(project, seq)
    previous = previous if previous.is_file() else None
    starts_from_rig = any(Path(s).name.startswith(f"{base}_") for s in layer.subLayerPaths)
    if not layer.rootPrims and not starts_from_rig:
        raise ValueError("aucune lumiere a publier : ajoute les lumieres apres le node FLUX Lighting")
    if not _defines_prims(layer) and not starts_from_rig:
        raise ValueError("le light rig ne contient que des modifications (over) : coche 'Partir du rig "
                         "publie' dans FLUX Lighting, ou cree les lumieres apres le node")

    parent = seq_light_dir(project, seq)
    ver = reserve_version(parent, base, LIGHT_EXT)
    root = flat_version_path(parent, base, ver, LIGHT_EXT)
    try:
        warnings = _flatten_rig(src, base, previous, root)
    except Exception:
        discard_rendered_version(parent, base, LIGHT_EXT, ver)
        raise
    last = lp.write_last(parent, base, LIGHT_EXT, root, ver, lp.MODE_LAYER, user=user)
    version = format_version(ver)
    append_log(parent, base, version, "light rig de sequence publie depuis FLUX Lighting", user or "flux")
    stages = {}
    for shot in shots_of_seq(load_tokens(project) or {}, seq):
        if ss.stage_versions(project, seq, shot):
            stages[shot] = ss.write_stage(project, seq, shot, user=user)["version"]
    log.info("Sequence light %s %s -> %s (%d stage(s))", base, version, root, len(stages))
    return {"base": base, "version": version, "folder": root.parent, "root": root, "last": last,
            "stages": stages, "warnings": warnings}

# maya_usd_presets.py — what each USD preset of the Publisher takes from a Maya scene
# (2026-09-26, ADR 0034). Runs INSIDE Maya (Python 3.10), pxr-free: it fills the
# features.usd_export contract, the FLUX backend authors the USD.
#
#   anim  : the rotations of the joints that move (translations of the root motion
#           as an option), baked per frame then reduced WITHOUT changing the motion,
#           smooth or step (held keys).
#   camera: the shot cameras (2026-09-27, shot LAYOUT), world transform + focal
#           baked per frame when they move.
#   light : the shot lights (shot LIGHT), world transform + intensity baked per frame.
# A model, a rig and a look go through the export of Maya itself (maya_usd_native_export).
# The preview (maya_usd_preview) lists what each preset would take, with the same
# scene sweeps as the export.

from __future__ import annotations

from core.logger import get_logger

log = get_logger(__name__)

try:
    import maya.api.OpenMaya as om           # type: ignore[import]
    import maya.cmds as cmds                 # type: ignore[import]
    _IN_MAYA = True
except ImportError:                          # pragma: no cover - outside Maya
    om = cmds = None                   # type: ignore[assignment]
    _IN_MAYA = False


class PresetError(RuntimeError):
    """What the artist must fix in the scene (said in the Publisher as is)."""


# ── scene sweeps (shared with the preview) ──────────────────────────────────────

def _short(name: str) -> str:
    return name.rsplit("|", 1)[-1].rsplit(":", 1)[-1]


def _long(node: str) -> str:
    return (cmds.ls(node, long=True) or [node])[0]


def _selected() -> list[str]:
    return cmds.ls(selection=True, long=True, objectsOnly=True) or []


def mesh_transforms(scope: str, root: str | None = None) -> list[str]:
    """Mesh transforms (full paths) of the scene, of the selection (and everything
    under it) or under *root*. Intermediate shapes (skin "Orig") never count."""
    if root:
        shapes = cmds.listRelatives(root, allDescendents=True, type="mesh", fullPath=True) or []
    elif scope == "scene":
        shapes = cmds.ls(type="mesh", long=True) or []
    else:
        shapes = []
        for node in _selected():
            if cmds.nodeType(node) == "mesh":
                shapes.append(node)
            shapes += cmds.listRelatives(node, allDescendents=True, type="mesh", fullPath=True) or []
    out: list[str] = []
    for shp in shapes:
        if cmds.getAttr(shp + ".intermediateObject"):
            continue
        for tr in cmds.listRelatives(shp, parent=True, fullPath=True) or []:
            if tr not in out:
                out.append(tr)
    return out


def top_joint(joint: str) -> str:
    node = _long(joint)
    while True:
        parent = cmds.listRelatives(node, parent=True, type="joint", fullPath=True)
        if not parent:
            return node
        node = parent[0]


def joint_chain(root_joint: str) -> list[str]:
    """root + every joint under it, parents before children."""
    root = _long(root_joint)
    descendants = cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or []
    return [root] + list(reversed(descendants))


def scoped_joints(scope: str, root: str | None = None) -> list[str]:
    """Joints of the scene, of the selection (selected joints and every joint under a
    selected node) or under *root*."""
    if root:
        found = ([_long(root)] if cmds.nodeType(root) == "joint" else []) + (
            cmds.listRelatives(root, allDescendents=True, type="joint", fullPath=True) or [])
    elif scope == "scene":
        found = cmds.ls(type="joint", long=True) or []
    else:
        found = []
        for node in _selected():
            if cmds.nodeType(node) == "joint":
                found.append(node)
            found += cmds.listRelatives(node, allDescendents=True, type="joint", fullPath=True) or []
    seen: set[str] = set()
    return [j for j in found if not (j in seen or seen.add(j))]


def skeleton_roots(joints: list[str]) -> list[str]:
    """Top joint of each chain the joints belong to, in first-seen order."""
    roots: list[str] = []
    for j in joints:
        top = top_joint(j)
        if top not in roots:
            roots.append(top)
    return roots


def joint_tokens(joints: list[str]) -> list[str]:
    """UsdSkel joint paths ("Root/Hip/Knee"), relative to each chain's top joint, so the
    rig and the anim of one character always name a joint the same way."""
    from features.usd.api import sanitize_token

    out: list[str] = []
    for dag in joints:
        prefix = top_joint(dag).rsplit("|", 1)[0]
        rel = dag[len(prefix):].lstrip("|")
        out.append("/".join(sanitize_token(_short(p)) for p in rel.split("|") if p))
    return out


def skin_cluster(mesh: str) -> str | None:
    history = cmds.listHistory(mesh, pruneDagObjects=True) or []
    skins = cmds.ls(history, type="skinCluster") or []
    return skins[0] if skins else None


def skins_of(joints: list[str]) -> list[tuple[str, str]]:
    """(mesh transform, skinCluster) for every skin driven by one of *joints*.

    Only polygon meshes: a rig also skins NURBS surfaces (ribbons) or curves, which
    UsdSkel weights do not cover and MFnMesh cannot read."""
    jset = set(joints)
    pairs: list[tuple[str, str]] = []
    for sk in cmds.ls(type="skinCluster") or []:
        infl = {_long(i) for i in (cmds.skinCluster(sk, query=True, influence=True) or [])}
        if not infl & jset:
            continue
        for shp in cmds.skinCluster(sk, query=True, geometry=True) or []:
            if cmds.nodeType(shp) != "mesh":
                log.info("rig: %s ignore (%s skinne, pas un mesh)", shp, cmds.nodeType(shp))
                continue
            for tr in cmds.listRelatives(shp, parent=True, fullPath=True) or []:
                pair = (_long(tr), sk)
                if pair not in pairs:
                    pairs.append(pair)
    return pairs


def controllers() -> list[str]:
    """Rig controllers: transforms (not joints) holding a NURBS curve shape."""
    out: list[str] = []
    for crv in cmds.ls(type="nurbsCurve", long=True) or []:
        if cmds.getAttr(crv + ".intermediateObject"):
            continue
        for tr in cmds.listRelatives(crv, parent=True, fullPath=True) or []:
            if cmds.nodeType(tr) != "joint" and tr not in out:
                out.append(tr)
    return out


def scene_key_times(start: float, end: float) -> list[float]:
    """Time of every key of the scene's time-driven curves inside [start, end]."""
    from dcc.maya.maya_keys import TIME_CURVE_TYPES

    curves = cmds.ls(type=list(TIME_CURVE_TYPES)) or []
    times = cmds.keyframe(curves, query=True, timeChange=True) if curves else None
    return sorted({float(t) for t in (times or []) if start - 1e-6 <= float(t) <= end + 1e-6})


# ── low level reads ──────────────────────────────────────────────────────────────

def _dag(node: str):
    sel = om.MSelectionList()
    sel.add(node)
    return sel.getDagPath(0)


def _shape(mesh: str) -> str:
    shapes = cmds.listRelatives(mesh, shapes=True, type="mesh", noIntermediate=True, fullPath=True) or []
    return shapes[0] if shapes else mesh


def _m16(values) -> tuple:
    return tuple(float(v) for v in values)


# ── anim ──────────────────────────────────────────────────────────────────────────

def _local_trs(dag: str):
    m = om.MTransformationMatrix(om.MMatrix(_m16(cmds.getAttr(f"{dag}.matrix"))))
    t = m.translation(om.MSpace.kTransform)
    q = m.rotation(asQuaternion=True)
    s = m.scale(om.MSpace.kTransform)
    return (t[0], t[1], t[2]), (q[0], q[1], q[2], q[3]), (s[0], s[1], s[2])


def anim_asset(asset: str, scope: str, opts: dict, frame_start: int, frame_end: int,
               root: str | None = None):
    """Rotations of the joints that move over [start, end], baked per frame.

    translate: "all" (default: every translating joint), "root" (the highest translating
    joints: the root motion, whatever the rig calls them) or "none" (rotations only,
    static translations). interpolation "held" holds each key of the
    scene until the next (step); reduce drops the samples a consumer rebuilds exactly."""
    from features.usd.api import (
        AnimData, LightAsset, SkeletonData, hold_keys, reduce_samples, rotation_moves, translation_roots, vector_moves,
    )

    found = scoped_joints(scope, root)
    if not found:
        if scope == "selection" and not root:
            raise PresetError("aucun joint selectionne : selectionne le squelette anime "
                              "(ou passe le scope en scene)")
        raise PresetError("aucun joint dans la scene : rien a exporter")
    wanted = set(found)
    joints = [j for r in skeleton_roots(found) for j in joint_chain(r) if j in wanted]
    tokens = joint_tokens(joints)
    times = list(range(int(frame_start), int(frame_end) + 1))
    if len(times) < 2:
        raise PresetError(f"plage {frame_start}-{frame_end} trop courte : il faut au moins 2 images")

    now = cmds.currentTime(query=True)
    rows_t, rows_r, rows_s = [], [], []
    try:
        for t in times:
            cmds.currentTime(t, edit=True)
            trs = [_local_trs(j) for j in joints]
            rows_t.append([x[0] for x in trs])
            rows_r.append([x[1] for x in trs])
            rows_s.append([x[2] for x in trs])
    finally:
        cmds.currentTime(now, edit=True)

    n = len(joints)
    rotating = [i for i in range(n) if rotation_moves([r[i] for r in rows_r])]
    moving_t = [i for i in range(n) if vector_moves([r[i] for r in rows_t])]
    mode = str(opts.get("translate") or "all")
    if mode == "all":
        translating = moving_t
    elif mode == "root":
        roots = set(translation_roots(tokens, [tokens[i] for i in moving_t]))
        translating = [i for i in moving_t if tokens[i] in roots]
    else:
        translating = []
    keep = sorted(set(rotating) | set(translating))
    if not keep:
        raise PresetError(f"aucun joint ne tourne entre {frame_start} et {frame_end} : rien a exporter")
    if any(vector_moves([r[i] for r in rows_s], 1e-4) for i in keep):
        log.warning("anim: echelles de joints animees ignorees (rotations seulement)")
    skipped_t = [tokens[i] for i in moving_t if i not in translating]
    if skipped_t and mode != "all":
        log.info("anim: translations animees non exportees sur %d joint(s) (%s)", len(skipped_t),
                 ", ".join(_short(t) for t in skipped_t[:4]))

    try:
        import maya.mel as mel  # type: ignore[import]
        fps = float(mel.eval("currentTimeUnitToFPS()"))
    except Exception:           # noqa: BLE001
        fps = None
    sampled_t = bool(translating)
    anim = AnimData(
        joints=[tokens[i] for i in keep],
        times=[float(t) for t in times],
        rotations=[[row[i] for i in keep] for row in rows_r],
        translations=([[row[i] for i in keep] for row in rows_t] if sampled_t
                      else [[rows_t[0][i] for i in keep]]),
        scales=[[rows_s[0][i] for i in keep]],
        fps=fps, translations_static=not sampled_t, scales_static=True,
    )
    if str(opts.get("interpolation") or "smooth") == "held":
        anim = hold_keys(anim, [float(frame_start)] + scene_key_times(frame_start, frame_end))
    before = len(anim.times)
    if opts.get("reduce", True):
        anim = reduce_samples(anim)
    log.info("anim: %d joint(s) animes, %d-%d, %s, %d/%d echantillons gardes%s",
             len(anim.joints), frame_start, frame_end, anim.interpolation, len(anim.times), before,
             f", translations sur {len(translating)} joint(s)" if translating else "")
    return LightAsset(asset=asset, skeleton=SkeletonData([], [], []), anim=anim)


def _scene_fps() -> float | None:
    try:
        import maya.mel as mel  # type: ignore[import]
        return float(mel.eval("currentTimeUnitToFPS()"))
    except Exception:           # noqa: BLE001
        return None


def _bake(items: list, nodes: list[str], frame_start: int, frame_end: int, value) -> None:
    """Sample each node's world matrix and *value*(index) over [start, end]; fill
    items[i].times / transforms / values only for the items that change (a still
    camera or light stays static)."""
    times = list(range(int(frame_start), int(frame_end) + 1))
    if len(times) < 2 or not items:
        return
    now = cmds.currentTime(query=True)
    mats: list[list] = [[] for _ in items]
    vals: list[list] = [[] for _ in items]
    try:
        for t in times:
            cmds.currentTime(t, edit=True)
            for i, node in enumerate(nodes):
                mats[i].append(_m16(cmds.getAttr(f"{node}.worldMatrix[0]")))
                vals[i].append(value(i))
    finally:
        cmds.currentTime(now, edit=True)
    fps = _scene_fps()
    for i, item in enumerate(items):
        moves = any(any(abs(a - b) > 1e-6 for a, b in zip(mats[i][0], m)) for m in mats[i][1:])
        changes = any(abs(vals[i][0] - v) > 1e-6 for v in vals[i][1:])
        if not (moves or changes):
            continue
        item.times = [float(t) for t in times]
        item.transforms = mats[i]
        item.fps = fps
        yield_vals = vals[i] if changes else []
        if hasattr(item, "focal_lengths"):
            item.focal_lengths = yield_vals
        else:
            item.intensities = yield_vals


def _scope_selection(scope: str) -> set[str]:
    return set(cmds.ls(selection=True, long=True) or []) if scope == "selection" else set()


def camera_asset(asset: str, scope: str, opts: dict, frame_start: int, frame_end: int):
    """Shot cameras (LAYOUT): every user camera of the scope, baked when it moves."""
    from dcc.maya import maya_usd_light_export as lx
    from features.usd.api import LightAsset, SkeletonData

    nodes = lx._camera_nodes(scope, _scope_selection(scope))
    if not nodes:
        raise PresetError("aucune camera a exporter (persp / top / front / side ignorees) : "
                          "cree la camera du plan, ou passe le scope en scene")
    cams = [lx._camera_data(tr, shp) for tr, shp in nodes]
    if opts.get("animated", True):
        _bake(cams, [tr for tr, _ in nodes], frame_start, frame_end,
              lambda i: float(cmds.getAttr(f"{nodes[i][1]}.focalLength")))
    log.info("camera: %d camera(s), %d animee(s), %d-%d", len(cams),
             sum(1 for c in cams if c.times), frame_start, frame_end)
    return LightAsset(asset=asset, skeleton=SkeletonData([], [], []), cameras=cams)


def light_asset(asset: str, scope: str, opts: dict, frame_start: int, frame_end: int):
    """Shot lights (LIGHT): every Maya light of the scope, baked when it moves."""
    from dcc.maya import maya_usd_light_export as lx
    from features.usd.api import LightAsset, SkeletonData

    nodes = lx._light_nodes(scope, _scope_selection(scope))
    if not nodes:
        raise PresetError("aucune lumiere Maya a exporter (directional, point, spot, area, "
                          "ambient) : ajoute-en une, ou passe le scope en scene")
    lights = [lx._light_data(tr, shp, mt) for tr, shp, mt in nodes]
    if opts.get("animated", True):
        _bake(lights, [tr for tr, _, _ in nodes], frame_start, frame_end,
              lambda i: float(cmds.getAttr(f"{nodes[i][1]}.intensity")))
    log.info("light: %d lumiere(s), %d animee(s), %d-%d", len(lights),
             sum(1 for lt in lights if lt.times), frame_start, frame_end)
    return LightAsset(asset=asset, skeleton=SkeletonData([], [], []), lights=lights)


def build(preset: str, asset: str, scope: str, opts: dict, frame_start: int | None,
          frame_end: int | None, root: str | None = None):
    """LightAsset for *preset* ("anim" | "camera" | "light");
    PresetError says what is wrong."""
    if preset in ("camera", "light"):
        fs = int(frame_start if frame_start is not None else cmds.playbackOptions(query=True, minTime=True))
        fe = int(frame_end if frame_end is not None else cmds.playbackOptions(query=True, maxTime=True))
        maker = camera_asset if preset == "camera" else light_asset
        return maker(asset, scope, opts, fs, fe)
    if preset == "anim":
        fs = int(frame_start if frame_start is not None else cmds.playbackOptions(query=True, minTime=True))
        fe = int(frame_end if frame_end is not None else cmds.playbackOptions(query=True, maxTime=True))
        return anim_asset(asset, scope, opts, fs, fe, root)
    raise PresetError(f"preset inconnu : {preset}")

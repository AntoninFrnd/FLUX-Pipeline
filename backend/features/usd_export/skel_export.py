# skel_export.py — author what a shot publishes (motion of a character, cameras, lights) from plain data.
#
# pxr is imported at module load; this module is only imported by the DCC exporters
# and its tests, never at sidecar boot (keeps the FastAPI process pxr-free).

from __future__ import annotations

from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdSkel, Vt

from core.logger import get_logger

from ..usd_assembler.structure.naming import sanitize_token
from .contract import AnimData, LightAsset, Mat4

__all__ = ["ANIM_SUBPATH", "GEO_RENDER_SCOPE", "SKELETON_SUBPATH", "author_light_asset", "author_motion_only"]

log = get_logger("usd_export.skel")

_IDENTITY: Mat4 = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)

# Prim layout inside the root (ADR 0019, SideFX Component Builder + UsdSkel):
#   /<name>                 SkelRoot
#   /<name>/geo/render/<m>  meshes          /<name>/geo/proxy  (usd_proxy)
#   /<name>/skel/Skeleton   /<name>/skel/Anim
GEO_RENDER_SCOPE = "geo/render"
SKELETON_SUBPATH = "skel/Skeleton"
ANIM_SUBPATH = "skel/Anim"


# ── helpers ─────────────────────────────────────────────────────────────────────

def _mat(m: Mat4 | None) -> Gf.Matrix4d:
    return Gf.Matrix4d(*(m if m is not None else _IDENTITY))


def _new_stage(path: Path, fmt: str) -> Usd.Stage:
    # The `format` arg only accepts usda/usdc; a .usd extension is inferred (crate).
    args = {"format": fmt} if fmt in ("usda", "usdc") else {}
    layer = Sdf.Layer.CreateNew(str(path).replace("\\", "/"), args=args)
    return Usd.Stage.Open(layer)


# ── layer authoring ──────────────────────────────────────────────────────────────

def _define_scopes(stage: Usd.Stage, path: str) -> None:
    """Scope prims for every missing ancestor between the root and *path* (Solaris layout)."""
    parts = [p for p in path.split("/") if p]
    for i in range(2, len(parts)):
        sub = "/" + "/".join(parts[:i])
        if not stage.GetPrimAtPath(sub):
            UsdGeom.Scope.Define(stage, sub)


def _write_anim_samples(uanim: UsdSkel.Animation, anim: AnimData) -> None:
    """Translations / rotations / scales of the animated joints. A static channel is a
    default value (no samples); rotations are always sampled. The interpolation the
    artist chose is noted on the prim (held = step keys, already baked in the samples)."""
    t_attr = uanim.CreateTranslationsAttr()
    r_attr = uanim.CreateRotationsAttr()
    s_attr = uanim.CreateScalesAttr()

    def _t(row):
        return Vt.Vec3fArray([Gf.Vec3f(*v) for v in row])

    def _s(row):
        return Vt.Vec3hArray([Gf.Vec3h(*v) for v in row])

    if anim.translations_static and anim.translations:
        t_attr.Set(_t(anim.translations[0]))
    if anim.scales_static and anim.scales:
        s_attr.Set(_s(anim.scales[0]))
    for i, t in enumerate(anim.times):
        if not anim.translations_static:
            t_attr.Set(_t(anim.translations[i]), t)
        # Gf.Quatf(real, i, j, k); contract stores (x, y, z, w)
        r_attr.Set(Vt.QuatfArray([Gf.Quatf(q[3], q[0], q[1], q[2]) for q in anim.rotations[i]]), t)
        if not anim.scales_static:
            s_attr.Set(_s(anim.scales[i]), t)
    uanim.GetPrim().SetCustomDataByKey("flux:interpolation", anim.interpolation or "smooth")


def _author_camera_layer(path: Path, root_path: str, cameras, fmt: str) -> None:
    """Camera layer: a UsdGeom.Camera per DCC camera (mm apertures)."""
    stage = _new_stage(path, fmt)
    stage.OverridePrim(root_path)
    for cam in cameras:
        cpath = f"{root_path}/{sanitize_token(cam.name)}"
        ucam = UsdGeom.Camera.Define(stage, cpath)
        ucam.CreateProjectionAttr(cam.projection)
        ucam.CreateFocalLengthAttr(float(cam.focal_length))
        ucam.CreateHorizontalApertureAttr(float(cam.horizontal_aperture))
        ucam.CreateVerticalApertureAttr(float(cam.vertical_aperture))
        ucam.CreateClippingRangeAttr(Gf.Vec2f(float(cam.clipping_range[0]), float(cam.clipping_range[1])))
        if cam.fstop is not None:
            ucam.CreateFStopAttr(float(cam.fstop))
        if cam.focus_distance is not None:
            ucam.CreateFocusDistanceAttr(float(cam.focus_distance))
        xform_op = UsdGeom.Xformable(ucam).AddTransformOp()
        if cam.times and cam.transforms:
            for t, m in zip(cam.times, cam.transforms):
                xform_op.Set(_mat(m), Usd.TimeCode(float(t)))
        else:
            xform_op.Set(_mat(cam.transform))
        if cam.times and cam.focal_lengths:
            focal = ucam.GetFocalLengthAttr()
            for t, f in zip(cam.times, cam.focal_lengths):
                focal.Set(float(f), Usd.TimeCode(float(t)))
    _set_sampled_range(stage.GetRootLayer(), cameras)
    stage.SetDefaultPrim(stage.GetPrimAtPath(root_path))
    stage.GetRootLayer().Save()


def _set_sampled_range(layer: Sdf.Layer, items) -> None:
    """Frame range + frame rate of animated cameras / lights (same rule as the anim layer)."""
    times = [t for it in items for t in (it.times or [])]
    fps = next((it.fps for it in items if it.fps), None)
    if times:
        layer.startTimeCode = float(min(times))
        layer.endTimeCode = float(max(times))
    if times and fps:
        layer.timeCodesPerSecond = float(fps)
        layer.framesPerSecond = float(fps)


def _author_light_layer(path: Path, root_path: str, lights, fmt: str) -> None:
    """Light layer: a UsdLux light per DCC light. Each attr is guarded so UsdLux
    API differences across USD versions never break the whole export."""
    from pxr import UsdLux

    makers = {
        "distant": UsdLux.DistantLight,
        "point":   UsdLux.SphereLight,
        "spot":    UsdLux.SphereLight,
        "rect":    UsdLux.RectLight,
        "disk":    UsdLux.DiskLight,
        "dome":    UsdLux.DomeLight,
    }

    def _try(fn, *a):
        try:
            fn(*a)
        except Exception as exc:  # pragma: no cover - version guard
            log.warning("light attr skipped: %s", exc)

    stage = _new_stage(path, fmt)
    stage.OverridePrim(root_path)
    for lt in lights:
        maker = makers.get(lt.light_type, UsdLux.DistantLight)
        lpath = f"{root_path}/{sanitize_token(lt.name)}"
        ulight = maker.Define(stage, lpath)
        _try(ulight.CreateIntensityAttr, float(lt.intensity))
        _try(ulight.CreateExposureAttr, float(lt.exposure))
        _try(ulight.CreateColorAttr, Gf.Vec3f(*lt.color))
        _try(ulight.CreateNormalizeAttr, bool(lt.normalize))
        if lt.radius is not None and hasattr(ulight, "CreateRadiusAttr"):
            _try(ulight.CreateRadiusAttr, float(lt.radius))
        if lt.width is not None and hasattr(ulight, "CreateWidthAttr"):
            _try(ulight.CreateWidthAttr, float(lt.width))
        if lt.height is not None and hasattr(ulight, "CreateHeightAttr"):
            _try(ulight.CreateHeightAttr, float(lt.height))
        if lt.cone_angle is not None:
            try:
                shaping = UsdLux.ShapingAPI.Apply(ulight.GetPrim())
                shaping.CreateShapingConeAngleAttr(float(lt.cone_angle))
                if lt.cone_softness is not None:
                    shaping.CreateShapingConeSoftnessAttr(float(lt.cone_softness))
            except Exception as exc:  # pragma: no cover - version guard
                log.warning("spot shaping skipped: %s", exc)
        xform_op = UsdGeom.Xformable(ulight).AddTransformOp()
        if lt.times and lt.transforms:
            for t, m in zip(lt.times, lt.transforms):
                xform_op.Set(_mat(m), Usd.TimeCode(float(t)))
        else:
            xform_op.Set(_mat(lt.transform))
        if lt.times and lt.intensities:
            intensity = ulight.GetIntensityAttr()
            for t, i in zip(lt.times, lt.intensities):
                _try(intensity.Set, float(i), Usd.TimeCode(float(t)))
    _set_sampled_range(stage.GetRootLayer(), lights)
    stage.SetDefaultPrim(stage.GetPrimAtPath(root_path))
    stage.GetRootLayer().Save()


def _set_time_range(layer: Sdf.Layer, anim: AnimData) -> None:
    """Frame range + frame rate, so a DCC timeline knows how long the motion lasts."""
    if anim.times:
        layer.startTimeCode = float(min(anim.times))
        layer.endTimeCode = float(max(anim.times))
    if anim.fps:
        layer.timeCodesPerSecond = float(anim.fps)
        layer.framesPerSecond = float(anim.fps)


def author_motion_only(asset: LightAsset, dest_dir: str | Path, *, fmt: str = "usda",
                       root_name: str | None = None) -> dict[str, Path]:
    """Motion only (2026-09-18): ``{asset}_anim`` holds the moving joints of the
    skeleton animation under ``/<root>/skel/Anim`` and binds it as the animation source
    of ``/<root>``; no skeleton, no geometry (they come from the asset's rig and model).
    Referenced onto an asset prim, it animates that asset. The root ``{asset}`` file
    sublayers it and carries the same frame range. Returns {"anim", "root"} -> Path.
    """
    if asset.anim is None or not asset.anim.joints:
        raise ValueError("aucune anim : rien ne bouge sur la plage demandee")
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    token = sanitize_token(root_name or asset.asset)
    root_path = f"/{token}"
    anim_path = f"{root_path}/{ANIM_SUBPATH}"

    anim_p = dest / f"{asset.asset}_anim.{fmt}"
    stage = _new_stage(anim_p, fmt)
    stage.OverridePrim(root_path)
    _define_scopes(stage, anim_path)
    uanim = UsdSkel.Animation.Define(stage, anim_path)
    uanim.CreateJointsAttr(Vt.TokenArray(asset.anim.joints))
    _write_anim_samples(uanim, asset.anim)
    binding = UsdSkel.BindingAPI.Apply(stage.GetPrimAtPath(root_path))
    binding.CreateAnimationSourceRel().SetTargets([Sdf.Path(anim_path)])
    # Defining skel/Anim also defined its ancestors: the root stays an "over", the
    # asset it is referenced onto owns it.
    stage.GetRootLayer().GetPrimAtPath(root_path).specifier = Sdf.SpecifierOver
    stage.SetDefaultPrim(stage.GetPrimAtPath(root_path))
    _set_time_range(stage.GetRootLayer(), asset.anim)
    stage.GetRootLayer().Save()

    root_p = dest / f"{asset.asset}.{fmt}"
    root_layer = _new_stage(root_p, fmt).GetRootLayer()
    root_layer.subLayerPaths = [anim_p.name]
    root_layer.defaultPrim = token
    _set_time_range(root_layer, asset.anim)
    root_layer.Save()
    log.info("Authored motion-only anim %s (%d joints, %d frames) -> %s",
             asset.asset, len(asset.anim.joints), len(asset.anim.times), root_p.name)
    return {"anim": anim_p, "root": root_p}


# ── public API ────────────────────────────────────────────────────────────────

def author_light_asset(
    asset: LightAsset, dest_dir: str | Path, *, fmt: str = "usda", root_name: str | None = None,
) -> dict[str, Path]:
    """Author the cameras and lights of a shot into *dest_dir*.

    Writes ``{asset}_cam``, ``{asset}_light`` and a root ``{asset}`` that sublayers them. The
    prim root (and defaultPrim) is *root_name*, else the asset token; file names always use
    ``asset.asset``. Returns a dict of {"cam", "light", "root"} -> Path.
    """
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    token = sanitize_token(root_name or asset.asset)
    root_path = f"/{token}"

    # Disjoint prims under the root: the order of the layers changes nothing.
    paths: dict[str, Path] = {}
    if asset.cameras:
        paths["cam"] = dest / f"{asset.asset}_cam.{fmt}"
        _author_camera_layer(paths["cam"], root_path, asset.cameras, fmt)
    if asset.lights:
        paths["light"] = dest / f"{asset.asset}_light.{fmt}"
        _author_light_layer(paths["light"], root_path, asset.lights, fmt)

    # Root file the resolver picks: defaultPrim + sublayer stack.
    root_p = dest / f"{asset.asset}.{fmt}"
    root_layer = _new_stage(root_p, fmt).GetRootLayer()
    root_layer.subLayerPaths = [path.name for path in paths.values()]
    root_layer.defaultPrim = token
    # Animated cameras / lights: the root carries their frame rate, so the sublayer's
    # time samples are not rescaled (timeCodesPerSecond mismatch) when composed.
    _set_sampled_range(root_layer, list(asset.cameras) + list(asset.lights))
    root_layer.Save()
    paths["root"] = root_p

    log.info("Authored %s (%d cameras, %d lights) -> %s",
             asset.asset, len(asset.cameras), len(asset.lights), root_p.name)
    return paths

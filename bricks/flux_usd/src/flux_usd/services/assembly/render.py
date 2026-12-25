"""Write how a shot is rendered: one layer of standard USD render prims, which `husk` and Solaris read alone.

`/Render/karma` holds the settings, `/Render/Products/karma` the image file, `/Render/Vars/<aov>` each AOV. The same for
`/Render/renderman`, with the beauty alone. The shot stacks this layer above its departments.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from pathlib import Path

from pxr import Gf, Sdf, Usd, UsdGeom, UsdRender

from flux_usd.core.render_plan import ENGINES, Aov, RenderPlan, RenderSettings, merge_levels
from flux_usd.core.reports import BuildReport, Finding, Level
from flux_usd.infrastructure.usd_files import open_anchored, write_layer
from flux_usd.services.assembly.layers import layer_problems, new_layer, open_unloaded

RENDER_SETTINGS = "/Render/karma"
RENDERMAN_SETTINGS = "/Render/renderman"
_PRODUCTS = "/Render/Products"
_VARS = "/Render/Vars"
_CAMERAS = "/cameras"

# The Hydra delegate of RenderMan, and its beauty: it does not name the AOVs like Karma.
_RENDERMAN = "HdPrmanLoaderRendererPlugin"
_RENDERMAN_BEAUTY = {
    # An AOV of the project may be called `a` too.
    "renderman_Ci": Aov("Ci", "raw", "color3f", "color3h", channel="Ci"),
    "renderman_a": Aov("a", "raw", "float", "half", channel="a"),
}

# What Karma adds to the standard USD of a render var.
_AOV_PREFIX = "driver:parameters:aov"
# How many overlapping objects a matte keeps in one pixel.
_CRYPTOMATTE_RANK = 6


def build_render(plan: RenderPlan, folder: Path) -> BuildReport:
    """Write in *folder* the render settings of *plan*. Nothing is written when the shot has no camera to render."""
    problems = list(layer_problems([plan.shot]))
    if problems:
        return BuildReport([], problems)

    choices = merge_levels(plan.levels)
    camera, findings = _choose_camera(plan.shot, choices.settings.camera)
    if not camera:
        return BuildReport([], findings)

    # No frame rate nor units: nothing in this layer moves or has a size.
    layer = new_layer({})
    stage = Usd.Stage.Open(layer)
    for scope in ("/Render", _PRODUCTS, _VARS):
        stage.DefinePrim(scope, "Scope")
    images = [_define_aov(stage, name, aov) for name, aov in choices.aovs.items()]
    karma = _define_settings(stage, RENDER_SETTINGS, choices.settings, camera, plan.output, images)
    _set(karma, "husk:default_delegate", Sdf.ValueTypeNames.String, ENGINES[choices.settings.engine])
    _set(karma, "karma:global:pathtracedsamples", Sdf.ValueTypeNames.Int, choices.settings.samples)

    beauty = [_define_aov(stage, name, aov) for name, aov in _RENDERMAN_BEAUTY.items()]
    renderman = _define_settings(stage, RENDERMAN_SETTINGS, choices.settings, camera, plan.output, beauty)
    _set(renderman, "husk:default_delegate", Sdf.ValueTypeNames.String, _RENDERMAN)

    file = folder / f"{plan.file_stem}.usda"
    write_layer(layer, folder, file)
    return BuildReport([str(file)], findings)


def find_cameras(shot: Path) -> list[str]:
    """The cameras that can render the *shot*, none when it has no file. Raises UsdFileError."""
    return _cameras(open_unloaded(open_anchored(shot))) if shot.is_file() else []


def _choose_camera(shot: Path, chosen: str) -> tuple[str, list[Finding]]:
    """The camera that renders, empty when there is none, and what to know about this choice."""
    cameras = find_cameras(shot)
    if chosen:
        if chosen in cameras:
            return chosen, []
        message = f"the chosen camera is not in the shot, which has: {', '.join(cameras) or 'none'}"
        return "", [Finding(Level.BLOCKING, "noCamera", chosen, message)]

    if not cameras:
        message = f"no camera under {_CAMERAS}: publish the one of the shot"
        return "", [Finding(Level.BLOCKING, "noCamera", str(shot), message)]
    if len(cameras) > 1:
        message = f"it renders, choose another one if needed: the shot has {', '.join(cameras)}"
        return cameras[0], [Finding(Level.WARNING, "severalCameras", cameras[0], message)]
    return cameras[0], []


def _cameras(shot: Usd.Stage) -> list[str]:
    root = shot.GetPrimAtPath(_CAMERAS)
    if not root:
        return []
    cameras: list[str] = []
    for prim in Usd.PrimRange(root):
        if prim.IsA(UsdGeom.Camera):
            cameras.append(str(prim.GetPath()))
    return cameras


def _define_settings(
    stage: Usd.Stage, path: str, settings: RenderSettings, camera: str, output: str, images: list[Sdf.Path]
) -> Usd.Prim:
    """The settings at *path*, and their product, which writes the *images* in the file *output*."""
    product = UsdRender.Product.Define(stage, f"{_PRODUCTS}/{Sdf.Path(path).name}")
    product.CreateProductTypeAttr("raster")
    product.CreateProductNameAttr(output)
    product.CreateOrderedVarsRel().SetTargets(images)

    render = UsdRender.Settings.Define(stage, path)
    render.CreateResolutionAttr(Gf.Vec2i(*settings.resolution))
    margin = settings.overscan / 100
    # The camera is not touched: the image file says which part of it is the frame.
    render.CreateDataWindowNDCAttr(Gf.Vec4f(-margin, -margin, 1 + margin, 1 + margin))
    render.CreateCameraRel().SetTargets([camera])
    render.CreateProductsRel().SetTargets([product.GetPath()])
    # Without it USD leaves out the geometry made for the render.
    render.CreateIncludedPurposesAttr(["default", "render"])
    render.CreateDisableMotionBlurAttr(not settings.motion_blur)
    return render.GetPrim()


def _define_aov(stage: Usd.Stage, name: str, aov: Aov) -> Sdf.Path:
    var = UsdRender.Var.Define(stage, f"{_VARS}/{name}")
    var.CreateSourceNameAttr(aov.source)
    var.CreateSourceTypeAttr(aov.source_type)
    var.CreateDataTypeAttr(aov.data_type)

    prim = var.GetPrim()
    _set(prim, f"{_AOV_PREFIX}:husk:name", Sdf.ValueTypeNames.String, aov.channel or name)
    _set(prim, f"{_AOV_PREFIX}:husk:format", Sdf.ValueTypeNames.Token, aov.pixel_format)
    if aov.pixel_filter:
        _set(prim, f"{_AOV_PREFIX}:karma:filter", Sdf.ValueTypeNames.String, aov.pixel_filter)
    if aov.is_cryptomatte:
        _set(prim, f"{_AOV_PREFIX}:karma:cryptomatte", Sdf.ValueTypeNames.Bool, True)
        _set(prim, f"{_AOV_PREFIX}:karma:cryptomatterank", Sdf.ValueTypeNames.Int, _CRYPTOMATTE_RANK)
    return prim.GetPath()


def _set(prim: Usd.Prim, name: str, value_type: Sdf.ValueTypeName, value: object) -> None:
    prim.CreateAttribute(name, value_type, custom=False).Set(value)

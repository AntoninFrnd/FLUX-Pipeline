"""Give the materials a look that the 3D view can draw, in the session of the view: no file is touched.

The real-time renderer knows MaterialX and UsdPreviewSurface; a PxrSurface would come out grey. Its colour, roughness
and colour texture are copied to a UsdPreviewSurface. A material that brings its own preview is drawn with it: the
renderer would choose its MaterialX, which it does not always manage and then draws grey.
"""

from __future__ import annotations

import glob
import os

from pxr import Sdf, Usd, UsdShade

REAL_TIME = ("glslfx", "mtlx", "")
COLOR_INPUTS = ("diffuseColor", "baseColor")
ROUGHNESS_INPUTS = ("specularRoughness", "roughness")
# RenderMan reads .tex, which nothing else does: the image it was made from usually lies beside it.
READABLE = (".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tx")


def preview_looks(stage: Usd.Stage) -> int:
    """Change in the session layer of *stage* the materials that would be drawn grey, and count them.

    A material inside an instance cannot be written over: it stays as it is.
    """
    materials = [UsdShade.Material(prim) for prim in stage.Traverse() if prim.IsA(UsdShade.Material)]
    only_renderman = [material for material in materials if _is_only_renderman(material)]
    with_preview = [material for material in materials if _has_preview_and_materialx(material)]
    with Usd.EditContext(stage, stage.GetSessionLayer()):
        for material in only_renderman:
            _add_preview(material)
        for material in with_preview:
            _leave_materialx(material)
    return len(only_renderman) + len(with_preview)


def _has_preview_and_materialx(material: UsdShade.Material) -> bool:
    preview = material.GetSurfaceOutput()
    materialx = material.GetSurfaceOutput("mtlx")
    if not (preview and preview.HasConnectedSource() and materialx and materialx.HasConnectedSource()):
        return False
    return material.ComputeSurfaceSource("")[0].GetIdAttr().Get() == "UsdPreviewSurface"


def _leave_materialx(material: UsdShade.Material) -> None:
    # The displacement alone is enough for the renderer to leave the preview.
    for output in (material.GetSurfaceOutput("mtlx"), material.GetDisplacementOutput("mtlx")):
        if output:
            output.GetAttr().SetConnections([])


def _is_only_renderman(material: UsdShade.Material) -> bool:
    if any(output.HasConnectedSource() for output in map(material.GetSurfaceOutput, REAL_TIME) if output):
        return False
    return _renderman_surface(material) is not None


def _renderman_surface(material: UsdShade.Material) -> UsdShade.Shader | None:
    output = material.GetSurfaceOutput("ri")
    if not output or not output.HasConnectedSource():
        return None
    shader = material.ComputeSurfaceSource("ri")[0]
    return shader or None


def _add_preview(material: UsdShade.Material) -> None:
    source = _renderman_surface(material)
    stage, path = material.GetPrim().GetStage(), material.GetPath().AppendChild("fluxPreview")
    surface = UsdShade.Shader.Define(stage, path)
    surface.CreateIdAttr("UsdPreviewSurface")

    color = surface.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f)
    color.Set(_value(source, COLOR_INPUTS) or (0.5, 0.5, 0.5))
    texture = _color_texture(source)
    if texture:
        color.ConnectToSource(_texture_output(stage, path, texture))

    roughness = _value(source, ROUGHNESS_INPUTS)
    if roughness is not None:
        surface.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(roughness)
    material.CreateSurfaceOutput().ConnectToSource(surface.CreateOutput("surface", Sdf.ValueTypeNames.Token))


def _value(shader: UsdShade.Shader, names: tuple[str, ...]) -> object | None:
    for name in names:
        value = shader.GetInput(name).Get() if shader.GetInput(name) else None
        if value is not None:
            return value
    return None


def _color_texture(shader: UsdShade.Shader) -> str:
    """The image plugged in the colour, through any node between them; empty without one that can be read."""
    waiting = [shader.GetInput(name) for name in COLOR_INPUTS if shader.GetInput(name)]
    seen: set[Sdf.Path] = set()
    while waiting:
        for source in waiting.pop().GetConnectedSources()[0]:
            node = UsdShade.Shader(source.source.GetPrim())
            if not node or node.GetPath() in seen:
                continue
            seen.add(node.GetPath())
            image = node.GetInput("filename")
            if image and image.Get():
                return _readable_image(image)
            waiting += node.GetInputs()
    return ""


def _readable_image(image: UsdShade.Input) -> str:
    value = image.Get()
    written = getattr(value, "path", str(value)).replace("_MAPID_", "<UDIM>")
    layer = image.GetAttr().GetPropertyStack(Usd.TimeCode.Default())[0].layer
    path = layer.ComputeAbsolutePath(written)
    stem, suffix = os.path.splitext(path)
    if suffix.lower() == ".tex":
        # Named image.tex or image.exr.tex.
        stem = os.path.splitext(stem)[0] if stem.lower().endswith(READABLE) else stem
        candidates = [stem + readable for readable in READABLE]
    else:
        candidates = [path]
    return next((file for file in candidates if _exists(file)), "")


def _exists(path: str) -> bool:
    return bool(glob.glob(glob.escape(path).replace("<UDIM>", "[0-9]" * 4)))


def _texture_output(stage: Usd.Stage, surface: Sdf.Path, file: str) -> UsdShade.Output:
    reader = UsdShade.Shader.Define(stage, surface.AppendChild("st"))
    reader.CreateIdAttr("UsdPrimvarReader_float2")
    reader.CreateInput("varname", Sdf.ValueTypeNames.String).Set("st")

    texture = UsdShade.Shader.Define(stage, surface.AppendChild("color"))
    texture.CreateIdAttr("UsdUVTexture")
    texture.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(file)
    for axis in ("wrapS", "wrapT"):
        texture.CreateInput(axis, Sdf.ValueTypeNames.Token).Set("repeat")
    coordinates = reader.CreateOutput("result", Sdf.ValueTypeNames.Float2)
    texture.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(coordinates)
    return texture.CreateOutput("rgb", Sdf.ValueTypeNames.Float3)

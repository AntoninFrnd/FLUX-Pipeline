"""Colour space of the textures: without it each render engine guesses, and they do not guess the same."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePath

from pxr import Sdf

_IMAGE_EXTENSIONS = frozenset(
    {".bmp", ".exr", ".hdr", ".jpeg", ".jpg", ".png", ".ptx", ".rat", ".tex", ".tga", ".tif", ".tiff", ".tx"}
)
# Shader inputs that give the colour space beside the file: UsdUVTexture, then Arnold.
_COLOR_SPACE_INPUTS = ("inputs:sourceColorSpace", "inputs:color_space")
# "auto" asks the engine to guess, which is the case to avoid.
_UNKNOWN = frozenset({"", "auto"})
# UsdUVTexture only reads its own input, and only knows these two values.
_PREVIEW_COLOR_SPACES = {"raw": "raw", "srgb": "sRGB", "srgb_texture": "sRGB"}


@dataclass(frozen=True)
class Texture:
    """One shader or material input that holds an image path."""

    attribute: Sdf.AttributeSpec
    file: str
    color_space: str
    """Empty when nothing states it."""


def find_textures(layer: Sdf.Layer) -> list[Texture]:
    """Every image read by the materials of *layer*, variants included."""
    attributes = _asset_attributes(layer)
    readers = _readers_by_source(attributes)

    textures: list[Texture] = []
    for attribute in attributes:
        file = _image_path(layer, attribute)
        if file:
            textures.append(Texture(attribute, file, _color_space(attribute, readers)))
    return textures


def share_known_color_spaces(layer: Sdf.Layer) -> None:
    """State the colour space of a texture that another shader of the same material states for the same image.

    Houdini writes it on the MaterialX shader and leaves it out of the preview shader it makes from it.
    """
    known: dict[tuple[Sdf.Path, str], dict[str, str]] = {}
    textures = find_textures(layer)
    for texture in textures:
        if texture.color_space:
            spaces = known.setdefault(_image_key(layer, texture), {})
            spaces[texture.color_space.lower()] = texture.color_space

    for texture in textures:
        spaces = known.get(_image_key(layer, texture), {})
        # Two different answers for one image: nothing says which one is right here.
        if not texture.color_space and len(spaces) == 1:
            _state_color_space(texture.attribute, next(iter(spaces.values())))


def _state_color_space(attribute: Sdf.AttributeSpec, color_space: str) -> None:
    shader = attribute.owner
    shader_id = shader.attributes.get("info:id")
    preview_space = _PREVIEW_COLOR_SPACES.get(color_space.lower())
    if shader_id is None or shader_id.default != "UsdUVTexture" or preview_space is None:
        attribute.SetInfo("colorSpace", color_space)
        return

    name = "inputs:sourceColorSpace"
    preview_input = shader.attributes.get(name) or Sdf.AttributeSpec(shader, name, Sdf.ValueTypeNames.Token)
    preview_input.default = preview_space


def _image_key(layer: Sdf.Layer, texture: Texture) -> tuple[Sdf.Path, str]:
    prim_path = texture.attribute.path.GetPrimPath()
    for path in prim_path.GetAncestorsRange():
        prim = layer.GetPrimAtPath(path)
        if prim is not None and prim.typeName == "Material":
            return path, texture.file
    return prim_path, texture.file


def _asset_attributes(layer: Sdf.Layer) -> list[Sdf.AttributeSpec]:
    attributes: list[Sdf.AttributeSpec] = []

    def collect(path: Sdf.Path) -> None:
        if not path.IsPrimPropertyPath() or not path.name.startswith("inputs:"):
            return
        attribute = layer.GetAttributeAtPath(path)
        if attribute is not None and attribute.typeName == Sdf.ValueTypeNames.Asset:
            attributes.append(attribute)

    layer.Traverse(Sdf.Path.absoluteRootPath, collect)
    return attributes


def _readers_by_source(attributes: list[Sdf.AttributeSpec]) -> dict[Sdf.Path, list[Sdf.AttributeSpec]]:
    """The inputs connected to each input: a path set on the material is read by a shader inside it."""
    readers: dict[Sdf.Path, list[Sdf.AttributeSpec]] = {}
    for attribute in attributes:
        for source in attribute.connectionPathList.GetAddedOrExplicitItems():
            readers.setdefault(source, []).append(attribute)
    return readers


def _image_path(layer: Sdf.Layer, attribute: Sdf.AttributeSpec) -> str:
    value = attribute.default
    times = layer.ListTimeSamplesForPath(attribute.path)
    if times:
        value = layer.QueryTimeSample(attribute.path, times[0])
    if not isinstance(value, Sdf.AssetPath):
        return ""
    return value.path if PurePath(value.path).suffix.lower() in _IMAGE_EXTENSIONS else ""


def _color_space(attribute: Sdf.AttributeSpec, readers: dict[Sdf.Path, list[Sdf.AttributeSpec]]) -> str:
    """The colour space written on the input, beside it, or on a shader that reads it."""
    candidates = [attribute.GetInfo("colorSpace") if attribute.HasInfo("colorSpace") else ""]
    for name in _COLOR_SPACE_INPUTS:
        neighbour = attribute.owner.attributes.get(name)
        if neighbour is not None:
            candidates.append(str(neighbour.default or ""))
    for reader in readers.get(attribute.path.StripAllVariantSelections(), []):
        candidates.append(_color_space(reader, readers))

    for candidate in candidates:
        if candidate.lower() not in _UNKNOWN:
            return candidate
    return ""

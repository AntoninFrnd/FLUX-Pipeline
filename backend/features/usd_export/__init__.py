# usd_export — light USD authoring of what a shot publishes, for the DCC exporters (Maya/Houdini):
#   anim  layer : UsdSkelAnimation with ONLY the animated joints of one character
#   cam / light layers : the cameras and the lights of the shot
# plus a root file that sublayers them.
#
# This package is PURE authoring: it takes plain Python data (no maya.cmds / hou),
# so the DCC glue only extracts data and calls publish_light_asset().

from .contract import AnimData, LightAsset, MeshData, SkeletonData


def __getattr__(name: str):
    # Lazy: the DCC extractors import .contract inside Maya / Houdini, whose Python has
    # neither pxr for sure nor the publish chain's deps (yaml via flux_core). Only the
    # backend touches the authoring / publish side.
    if name == "publish_light_asset":
        from .publish import publish_light_asset
        return publish_light_asset
    if name == "author_light_asset":
        from .skel_export import author_light_asset
        return author_light_asset
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "AnimData",
    "LightAsset",
    "MeshData",
    "SkeletonData",
    "author_light_asset",
    "publish_light_asset",
]

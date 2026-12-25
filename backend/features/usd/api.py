# api.py - the public door of the USD block: everything the rest of FLUX may call in USD.
#
# The USD block (features.usd, usd_assembler, usd_export) is rewritten after the bricks split: this
# list is what the rewrite must keep providing. Nothing outside the block imports its internals
# (contract usd-internals-are-private in backend/.importlinter).
#
# Names resolve on access, never at import: the DCC extractors import this module inside Maya and
# Houdini, whose Python may have neither pxr nor the publish chain's dependencies. No caching, so a
# test that patches the real function is seen here. backend.spec lists the block as hidden imports,
# because PyInstaller cannot see these targets.

from __future__ import annotations

import importlib

# module -> names; a ("public", "real") pair when the real name is too vague outside its module.
_PUBLIC: dict[str, tuple] = {
    "features.usd.asset_component": (
        "assemble_asset",
        "component_state",
    ),
    "features.usd._assembling": (
        "project_settings",
    ),
    "features.usd.department_file": (
        "prepare_department",
    ),
    "features.usd.outside_files": (
        "embed_outside_files",
        "self_contained",
    ),
    "features.usd.component_file": (
        "find_component",
    ),
    "features.usd.department_versions": (
        "USD_FORMAT",
        "base_in_asset",
        "find_made_on",
        "is_known_asset",
        "write_made_on",
    ),
    "features.usd.project_kit": (
        "write_project_kit",
    ),
    "features.usd.proxy": (
        "DEFAULT_MIN_TRIS",
        "DEFAULT_REDUCTION",
        "generate_proxy",
        "is_usd_asset",
    ),
    "features.usd.publish_hooks": (
        "USD_EXTS",
        "after_usd_publish",
        "generate_proxy_layer",
        "proxy_sibling",
        "follow_publish",
    ),
    "features.usd._shot_casting": (
        "find_changed_shots",
        "read_frame_ranges",
    ),
    "features.usd.reassembly": (
        "not_followed",
        "assembly_settings",
        "refresh_project",
        "refresh_shot",
    ),
    "features.usd._shot_lines": (
        ("shot_live_file", "find_shot_file"),
    ),
    "features.usd.shot_elements": (
        "find_cast_elements",
        "find_shown_version",
    ),
    "features.usd.shot_assembly": (
        "shot_state",
    ),
    "features.usd.shot_farm": (
        "farm_settings",
        "render_name",
        # The name that the render brick asks for in its port.
        ("write_stage", "write_farm_copy"),
    ),
    "features.usd.source_check": (
        "usd_source_problem",
    ),
    "flux_usd": (
        "UsdFileError",
    ),
    "features.usd_assembler.shot_light": (
        "publish_shot_light",
    ),
    "features.usd_assembler.structure.naming": (
        "sanitize_token",
    ),
    "features.usd_assembler.validate.publish_check": (
        "check_published_usd",
    ),
    "features.usd_export.contract": (
        "AnimData",
        "CameraData",
        "LightAsset",
        "LightData",
        "MeshData",
        "SkeletonData",
        "filter_animated_joints",
        "hold_keys",
        "light_asset_from_dict",
        "reduce_samples",
        "rotation_moves",
        "translation_roots",
        "vector_moves",
    ),
    "features.usd_export.publish": (
        "publish_light_asset",
    ),
}

_TARGETS: dict[str, tuple[str, str]] = {
    (entry if isinstance(entry, str) else entry[0]): (module, entry if isinstance(entry, str) else entry[1])
    for module, entries in _PUBLIC.items() for entry in entries
}

__all__ = sorted(_TARGETS)


def __getattr__(name: str):
    try:
        module, real = _TARGETS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
    return getattr(importlib.import_module(module), real)


def __dir__() -> list[str]:
    return list(__all__)

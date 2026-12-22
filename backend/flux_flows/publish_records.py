"""What Flows knows of a publish: its record, its infos, and the verdict keys shared by a run and its publish nodes.

Read by the publish events (hooks.py, nodes/event.py), PublishInfos (nodes/data.py), the publish of a route through
its flow (publish_runner.py) and the publish node packs. Everything comes from the file name and its extension: the
activity log keeps neither the software, the type nor the version.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from flux_naming.naming import parse_filename

# Run context key of a publish asked by a route: a shared dict {core_started, refused}.
PROBE_KEY = "publish_probe"
REFUSED_CODE = "E_PUBLISH_REFUSED"

SOFT_BY_EXT: dict[str, str] = {
    ".ma": "maya",
    ".mb": "maya",
    ".hip": "houdini",
    ".hipnc": "houdini",
    ".hiplc": "houdini",
    ".nk": "nuke",
    ".nknc": "nuke",
    ".spp": "painter",
    ".sbs": "designer",
    ".sbsar": "designer",
    ".zpr": "zbrush",
    ".ztl": "zbrush",
    ".zprj": "marvelous",
    ".zpac": "marvelous",
}
_IMAGE_EXTS = (".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".hdr", ".bmp", ".dpx")
_VIDEO_EXTS = (".mov", ".mp4", ".avi", ".mkv", ".webm")
_USD_EXTS = (".usd", ".usda", ".usdc", ".usdz")
_CACHE_EXTS = (".abc", ".vdb", ".bgeo", ".bgeo.sc", ".fbx", ".obj")
_TEXTURE_EXTS = (".tx", ".rat")
TYPE_BY_EXT: dict[str, str] = {
    **dict.fromkeys(_IMAGE_EXTS, "image"),
    **dict.fromkeys(_VIDEO_EXTS, "video"),
    **dict.fromkeys(SOFT_BY_EXT, "scene"),
    **dict.fromkeys(_USD_EXTS, "usd"),
    **dict.fromkeys(_CACHE_EXTS, "cache"),
    **dict.fromkeys(_TEXTURE_EXTS, "texture"),
}

# The infos of a publish: the tokens of its FLUX name, then what describes the file.
NAME_INFO_KEYS = ("type", "name", "ep", "seq", "shot", "step", "task", "variant")
PUBLISH_INFO_KEYS = (
    *("mode", "project", "soft", "user"),
    *NAME_INFO_KEYS,
    *("version", "file_type", "ext", "file", "path"),
)

_ITERATION_RE = re.compile(r"_(last|v\d+)$")

Record = dict[str, Any]


def publish_record(path: object, **meta: Any) -> Record:  # noqa: ANN401 - values of the journal, passed through
    """The ``publish`` record of a published file; *meta*: id, user, date, time when the caller knows them."""
    file = Path(str(path))
    ext = _extension(file.name)
    stem = file.name[: len(file.name) - len(ext)]

    base, version = stem, None
    iteration = _ITERATION_RE.search(stem)
    if iteration:
        base = stem[: iteration.start()]
        label = iteration.group(1)
        if label.startswith("v"):
            version = int(label[1:])

    return {
        "id": meta.get("id") or "",
        "path": str(file),
        "dir": str(file.parent),
        "file": file.name,
        "name": base,
        "version": version,
        "user": meta.get("user") or "",
        "date": meta.get("date") or "",
        "time": meta.get("time") or "",
        "soft": SOFT_BY_EXT.get(ext, ""),
        "type": TYPE_BY_EXT.get(ext, "other"),
        "ext": ext,
    }


def publish_infos(
    file_name: object,
    *,
    soft: str = "",
    project: str = "",
    user: str = "",
    path: object = "",
    version: int | None = None,
) -> Record:
    """The infos of a publish, asked or done. Unknown fields are "" (version None)."""
    infos: Record = dict.fromkeys(PUBLISH_INFO_KEYS, "")
    infos.update(project=project, soft=soft, user=user, path=str(path) if path else "", version=version)

    name = Path(str(file_name or path or "")).name
    if not name:
        return infos

    record = publish_record(path or name)
    infos.update(file_type=record["type"], ext=record["ext"], file=record["file"], soft=soft or record["soft"])
    if version is None:
        infos["version"] = record["version"]

    parsed = parse_filename(name)
    if parsed:
        infos["mode"] = "shot" if parsed["is_shot"] else "asset"
        infos["project"] = project or parsed.get("project") or ""
        for key in NAME_INFO_KEYS:
            infos[key] = parsed.get(key) or ""
    return infos


def type_tags(record: Record) -> list[str]:
    """The types a filter may name for this publish: an image or a video is also a "capture"."""
    kind = record.get("type") or "other"
    return [kind, "capture"] if kind in ("image", "video") else [kind]


def _extension(name: str) -> str:
    lowered = name.lower()
    return ".bgeo.sc" if lowered.endswith(".bgeo.sc") else Path(lowered).suffix

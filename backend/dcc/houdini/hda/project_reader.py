"""What a project holds, read in its folders: the code that lets a Houdini node find its file without FLUX.

The nodes carry the text of this file (hda_common.py), so it imports nothing of FLUX and runs on the Python of
Houdini. The folders it reads:

- assets/{type}/{name}/{step}/{task}/{variant}/{vNNN or live}/{file}
- shots/[{ep}/]{seq}/{shot}/{step}/{task}/{variant}/{vNNN or live}/{file}
- {asset or shot}/usd/{asset, set or shot}_{name}.usda: the assembled file, it follows the live versions
"""

# pyright: reportMissingTypeStubs=false, reportAttributeAccessIssue=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false

import json
import os
import re
from collections.abc import Iterable, Iterator
from pathlib import Path

LIVE = "live"
DEFAULT_VARIANT = "main"
PROJECTS_FOLDER = "DOSSIER_PROJETS"
TOKENS_FILE = "_flux_setup/tokens.json"

ASSET_LEVELS = ("type", "name", "step", "task", "variant")
SHOT_LEVELS = ("ep", "seq", "shot", "step", "task", "variant")
NOT_A_CHOICE = ("usd", "work", LIVE)

# The format a node loads when one publish holds several; any other comes after, scenes of a DCC last.
FORMAT_ORDER = (".usd", ".usda", ".usdc", ".usdz", ".abc", ".bgeo.sc", ".bgeo", ".geo", ".obj", ".fbx")
SCENE_FORMATS = (".ma", ".mb", ".hip", ".hiplc", ".hipnc")
USD_FORMATS = (".usd", ".usda", ".usdc", ".usdz")

_VERSION = re.compile(r"v\d+")
# A .link is no content: it names the file to load.
_SINGLE_FILE = re.compile(r"_(?:live|v\d+)(\.[a-z][a-z0-9.]*)(?<!\.link)$", re.IGNORECASE)
_FRAME = re.compile(r"_v\d+\.\d+\.[a-z0-9.]+$", re.IGNORECASE)


# -- projects --


def projects_folder(flux_root: str, open_project: str) -> Path | None:
    """The folder of all the projects: the one of FLUX, else the one that holds the project of the scene."""
    in_flux = Path(flux_root) / PROJECTS_FOLDER
    if flux_root and in_flux.is_dir():
        return in_flux
    return Path(open_project).parent if open_project else None


def subfolders(folder: Path) -> list[str]:
    """Names of the folders of *folder*, sorted, without the hidden ones; [] when it cannot be read."""
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return []
    names = [entry.name for entry in entries if entry.is_dir()]
    return sorted(name for name in names if name[0] not in "._")


# -- published files --


def choices(project: Path, entity: dict[str, str], level: str) -> list[str]:
    """What exists on disk for *level* ("type", "step"...), under the choices already made in *entity*."""
    folder = _folder_above(project, entity, level)
    if folder is None:
        return []

    names = [name for name in subfolders(folder) if name not in NOT_A_CHOICE]
    if level == "ep":
        return sorted(_episodes(project).intersection(names))
    if level == "seq" and not entity.get("ep"):
        return sorted(set(names) - _episodes(project))
    if level == "variant" and DEFAULT_VARIANT in names:
        names.remove(DEFAULT_VARIANT)
        names.insert(0, DEFAULT_VARIANT)
    return names


def versions(project: Path, entity: dict[str, str]) -> list[str]:
    """The versions that hold files: live first, then the newest number first."""
    folder = _folder_above(project, entity, "version")
    if folder is None:
        return []
    names = subfolders(folder)
    numbered = [name for name in names if _VERSION.fullmatch(name)]
    numbered.sort(key=_version_number, reverse=True)
    return [name for name in (LIVE, *numbered) if _holds_files(folder / name)]


def published_file(project: Path, entity: dict[str, str], version: str) -> Path | None:
    """The file to load, or the first frame of a sequence; None when nothing is published."""
    folder = _folder_above(project, entity, "version")
    if folder is None:
        return None
    if version != LIVE:
        return _file_to_load([folder / version])

    # A heavy publish has no copy in live/: a small .link file there names the version.
    places = [folder / LIVE]
    for link in (folder / LIVE).glob("*.link"):
        target = _link_target(link)
        if target is not None:
            places.append(target)
    file = _file_to_load(places)
    if file is not None:
        return file

    # Images rendered straight in a version folder: live is the newest of them.
    numbered = versions(project, entity)
    return _first_frame(_files(folder / numbered[0])) if numbered else None


def _folder_above(project: Path, entity: dict[str, str], level: str) -> Path | None:
    """The folder that lists *level*, None while a choice before it is missing."""
    levels = SHOT_LEVELS if entity.get("kind") == "shot" else ASSET_LEVELS
    folder = project / ("shots" if entity.get("kind") == "shot" else "assets")
    for above in levels:
        if above == level:
            break
        value = entity.get(above)
        if value:
            folder /= value
        elif above != "ep":
            return None
    return folder


def _episodes(project: Path) -> set[str]:
    # Nothing in the folders tells an episode from a sequence: the project keeps the list.
    try:
        document = json.loads((project / TOKENS_FILE).read_text(encoding="utf-8"))
        return set(document["ep"])
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def _version_number(name: str) -> int:
    return int(name[1:])


def _holds_files(folder: Path) -> bool:
    return any(_files(folder))


def _files(folder: Path) -> Iterator[Path]:
    """The files of a version, without the notes of FLUX and the files being written."""
    try:
        entries = list(folder.iterdir())
    except OSError:
        return
    for entry in entries:
        if entry.is_file() and entry.suffix != ".json" and not entry.name.startswith("~"):
            yield entry


def _link_target(link: Path) -> Path | None:
    """The file or the version folder that a .link names."""
    try:
        target = str(json.loads(link.read_text(encoding="utf-8"))["target"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    found = Path(os.path.normpath(link.parent / target))
    return found if found.exists() else None


def _file_to_load(places: list[Path]) -> Path | None:
    """The best single file of *places* (files or folders), else the first frame of a sequence."""
    files: list[Path] = []
    for place in places:
        files.extend([place] if place.is_file() else _files(place))

    single = [file for file in files if _SINGLE_FILE.search(file.name)]
    if single:
        return min(single, key=_format_rank)
    return _first_frame(files)


def _first_frame(files: Iterable[Path]) -> Path | None:
    frames = [file for file in files if _FRAME.search(file.name)]
    return min(frames, default=None)


def _format_rank(file: Path) -> tuple[int, str]:
    found = _SINGLE_FILE.search(file.name)
    extension = found.group(1).lower() if found else ""
    if extension in FORMAT_ORDER:
        return FORMAT_ORDER.index(extension), file.name
    return len(FORMAT_ORDER) + (extension in SCENE_FORMATS), file.name


# -- assembled USD files --


def assembled_files(project: Path) -> list[dict[str, str]]:
    """The assets, decors and shots that have an assembled file: key, kind, name, type, seq, path."""
    found = [*_assembled_assets(project), *_assembled_shots(project)]
    return sorted(found, key=lambda item: (item["kind"], item["seq"], item["name"]))


def _assembled_assets(project: Path) -> Iterator[dict[str, str]]:
    for file in project.glob("assets/*/*/usd/*.usda"):
        asset = file.parents[1]
        item = {"name": asset.name, "type": asset.parent.name, "seq": "", "path": file.as_posix()}
        if file.stem == f"asset_{asset.name}":
            yield {**item, "kind": "asset", "key": f"component:{asset.name}"}
        elif file.stem == f"set_{asset.name}":
            yield {**item, "kind": "decor", "key": f"assembly:{asset.name}"}


def _assembled_shots(project: Path) -> Iterator[dict[str, str]]:
    # With and without a folder of episode.
    for folder in ("shots/*/*/usd", "shots/*/*/*/usd"):
        for file in project.glob(f"{folder}/shot_*.usda"):
            shot = file.parents[1].name
            seq = file.parents[2].name
            if file.stem.endswith(f"_{seq}_{shot}"):
                yield {
                    "name": shot,
                    "type": "",
                    "seq": seq,
                    "path": file.as_posix(),
                    "kind": "shot",
                    "key": f"shot:{seq}/{shot}",
                }


# -- inside a USD file --


def usd_content(file: str) -> tuple[bool, str]:
    """(holds a character with its skeleton, prim where a stage puts the asset); (False, "") for another format."""
    if os.path.splitext(file)[1].lower() not in USD_FORMATS:
        return False, ""

    from pxr import Tf, Usd, UsdSkel  # noqa: PLC0415 - heavy, only for a USD file

    try:
        stage = Usd.Stage.Open(file)
    except Tf.ErrorException:
        return False, ""
    root = stage.GetDefaultPrim() or next(iter(stage.GetPseudoRoot().GetChildren()), None)
    if not root:
        return False, "/asset"

    # A skeleton outside a SkelRoot cannot be imported as a character: it stays plain geometry.
    is_character = False
    for prim in stage.Traverse():
        if prim.IsA(UsdSkel.Skeleton) and UsdSkel.Root.Find(prim):
            is_character = True
            break

    kind = Usd.ModelAPI(root).GetKind()
    if kind == "assembly":
        return is_character, f"/sets/{root.GetName()}"
    if is_character or kind in ("component", "subcomponent"):
        return is_character, f"/assets/{root.GetName()}"
    return is_character, f"/{root.GetName()}"


def shot_timing(file: str) -> tuple[tuple[int, int] | None, float]:
    """(first and last frame of an assembled shot, images per second); (None, 24) when the file does not say."""
    from pxr import Sdf, Tf  # noqa: PLC0415 - heavy, only for a USD file

    try:
        layer = Sdf.Layer.FindOrOpen(file)
        if layer is None:
            return None, 24.0
        # Houdini keeps the layers it has read: FLUX may have written this one again.
        layer.Reload()
    except Tf.ErrorException:
        return None, 24.0
    has_range = layer.HasStartTimeCode() and layer.HasEndTimeCode()
    frames = (int(layer.startTimeCode), int(layer.endTimeCode)) if has_range else None
    return frames, float(layer.framesPerSecond)

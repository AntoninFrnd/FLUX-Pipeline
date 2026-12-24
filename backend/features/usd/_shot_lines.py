"""Find what the departments have published for a shot.

A line is a folder of versions seen from the shot, `anim/polish/main/hero01`: step, task, variant, and the element when
the task publishes one file per element. Each element has its own live version.
"""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from core.publish_store.live_pointer import live_dir
from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import DEFAULT_VARIANT, LIVE_LABEL, PRODUCT_LAYOUT, PRODUCT_LIGHT, RESERVED_DIRS
from flux_naming.naming import FileTokens, build_filename, build_product_filename, get_base_name, project_token
from flux_naming.tokens import ep_of_seq, shot_key, tasks_of
from flux_usd import UsdFileError
from pxr import Sdf, Tf

from features.usd._assembling import Published, PublishLine

SEQUENCE_LIGHT = "sequence/light"
SEQUENCE_DECOR = "sequence/layout"

# The step where each department of the shot publishes. Who wins over whom is `SHOT_ORDER` of the brick.
_STEPS = {
    "lighting": "light",
    "fx": "fx",
    "simulation": "cfx",
    "crowd": "crowd",
    "animation": "anim",
    "layout": "layout",
}
# These publish one file per element.
ELEMENT_DEPARTMENTS = frozenset({"fx", "simulation", "animation"})

# The camera has a task of its own in the layout step: fixing it does not publish the layout again.
_CAMERA = "camera"


@dataclass(frozen=True)
class ShotLine:
    """What one task publishes for the shot, or for one element of it."""

    department: str
    publishes: PublishLine
    is_main: bool = True
    """False for a variant beside `main`: a test, which the shot never takes by itself."""

    @property
    def replaces_others(self) -> bool:
        """True when the tasks of an element replace each other: old blocking values would show through the polish."""
        return self.department == "animation"

    def load(self, version: str) -> Published | None:
        """The file of *version*, `live` included."""
        return self.publishes.live() if version == LIVE_LABEL else self.publishes.at(version)


def shot_tokens(project: Path, sequence: str, shot: str) -> FileTokens:
    """The name slots of the shot. Raises ValueError when the project does not know it."""
    tokens = load_tokens(project)
    if shot_key(sequence, shot) not in tokens["shot"]:
        raise ValueError(f"unknown shot in {project.name}: {sequence}/{shot}")
    return {"project": project_token(project), "ep": ep_of_seq(tokens, sequence), "seq": sequence, "shot": shot}


def find_lines(project: Path, shot: FileTokens) -> dict[str, ShotLine]:
    """Every line that has a live version, the most advanced task of each department first."""
    lines = {
        SEQUENCE_LIGHT: ShotLine("sequence", _sequence_line(project, shot, PRODUCT_LIGHT)),
        SEQUENCE_DECOR: ShotLine("sequence", _sequence_line(project, shot, PRODUCT_LAYOUT)),
    }
    for department, step in _STEPS.items():
        lines.update(_department_lines(project, {**shot, "is_shot": True, "step": step}, department))
    return {key: line for key, line in lines.items() if line.publishes.live() is not None}


def _sequence_line(project: Path, shot: FileTokens, product: str) -> PublishLine:
    sequence = {key: value for key, value in shot.items() if key != "shot"}
    base = get_base_name(build_product_filename(sequence, product))
    return PublishLine(layout.product_dir(project, sequence, product), base)


def _department_lines(project: Path, step: FileTokens, department: str) -> Iterator[tuple[str, ShotLine]]:
    for task in _published_tasks(project, step):
        content = _CAMERA if (department, task) == ("layout", _CAMERA) else department
        # `main` first: it is what the shot takes by itself.
        task_folder = layout.variant_dir(project, {**step, "task": task, "variant": DEFAULT_VARIANT}).parent
        for variant in sorted(_folders(task_folder), key=lambda name: (name != DEFAULT_VARIANT, name)):
            slots = {**step, "task": task, "variant": variant}
            folder, base = task_folder / variant, get_base_name(build_filename(slots))
            elements = _elements(folder, base) if department in ELEMENT_DEPARTMENTS else [""]
            for element in elements:
                key = "/".join(filter(None, (step["step"], task, variant, element)))
                yield key, ShotLine(content, PublishLine(folder, base, element), variant == DEFAULT_VARIANT)


def _published_tasks(project: Path, step: FileTokens) -> list[str]:
    """The tasks of *step* that have a folder, the most advanced of the project first, the unknown ones last."""
    known = tasks_of(load_tokens(project), step["step"], is_shot=True)
    step_folder = layout.variant_dir(project, {**step, "task": known[0], "variant": DEFAULT_VARIANT}).parent.parent
    return sorted(_folders(step_folder), key=lambda task: (-known.index(task) if task in known else 1, task))


def _folders(parent: Path) -> list[str]:
    if not parent.is_dir():
        return []

    names: list[str] = []
    for folder in parent.iterdir():
        if folder.is_dir() and folder.name not in RESERVED_DIRS:
            names.append(folder.name)
    return names


def _elements(folder: Path, base: str) -> list[str]:
    """The elements that have a live file in *folder*, from their names: `<base>_live_hero01.usd`."""
    prefix = f"{base}_{LIVE_LABEL}_"
    return sorted({file.stem.removeprefix(prefix) for file in live_dir(folder).glob(f"{prefix}*.usd*")})


# ── Place in the shot ──────────────────────────────────────────────────────────


def element_path(file: Path, element: str) -> str | None:
    """Where *file* writes *element* in the shot, None when it does not hold it. Raises UsdFileError.

    The name is never cut to guess the asset: the file itself tells, `/assets/char/hero01`.
    """
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(file))
    except Tf.ErrorException as exc:
        raise UsdFileError(f"{file} is not a readable USD file: {exc}") from exc
    if layer is None:
        raise UsdFileError(f"{file} is not a readable USD file")

    pending = list(layer.rootPrims)
    while pending:
        prim = pending.pop(0)
        if _element_name(prim.path) == element:
            return str(prim.path)
        if prim.path.pathElementCount < _DEEPEST_ELEMENT:
            pending.extend(prim.nameChildren)
    return None


# `/sets/street/prop/lamp01`
_DEEPEST_ELEMENT = 4


def _element_name(path: Sdf.Path) -> str:
    """The name of an element, unique in the shot: that of its prim, after the one of its decor when it is in one."""
    names = str(path).strip("/").split("/")
    if names[0] == "sets" and len(names) == _DEEPEST_ELEMENT:
        # `streetLamp01`
        return f"{names[1]}{names[3][0].upper()}{names[3][1:]}"
    return names[-1]

"""Find what the departments have published for a shot.

A line is a folder of versions seen from the shot, `anim/polish/main/hero01`: step, task, variant, and the element when
the task publishes one file per element. Each element has its own live version. The sequence shares its own lines with
all its shots, `sequence/light` or `sequence/anim/hero01`.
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
from flux_naming.constants import DEFAULT_VARIANT, LIVE_LABEL, RESERVED_DIRS
from flux_naming.naming import FileTokens, build_filename, build_product_filename, get_base_name, project_token
from flux_naming.tokens import ep_of_seq, shot_key, tasks_of
from flux_usd import Finding, Level, UsdFileError
from pxr import Sdf, Tf

from features.usd._assembling import Published, PublishLine

SEQUENCE_LIGHT = "sequence/light"
SEQUENCE_DECOR = "sequence/layout"

# The step where each department of the shot publishes. Who wins over whom is `SHOT_ORDER` of the brick.
STEPS = {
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

# The render settings of a shot, written by FLUX: no department publishes them.
PRODUCT_RENDER = "render"


@dataclass(frozen=True)
class ShotLine:
    """What one task publishes for the shot, or for one element of it."""

    department: str
    publishes: PublishLine
    is_main: bool = True
    """False for a variant beside `main`: a test, which the shot never takes by itself."""
    is_shared: bool = False
    """True for what the sequence publishes for all its shots."""

    @property
    def layer(self) -> str:
        """Where the shot stacks it: what the sequence shares is under everything that the shot has of its own."""
        return "sequence" if self.is_shared else self.department

    @property
    def replaces_others(self) -> bool:
        """True when the tasks of an element replace each other: old blocking values would show through the polish.

        Not for a file that holds several elements: the next task may hold fewer of them.
        """
        return self.department == "animation" and bool(self.publishes.element)

    def load(self, version: str) -> Published | None:
        """The file of *version*, `live` included."""
        return self.publishes.live() if version == LIVE_LABEL else self.publishes.at(version)


def shot_tokens(project: Path, sequence: str, shot: str) -> FileTokens:
    """The name slots of the shot. Raises ValueError when the project does not know it."""
    tokens = load_tokens(project)
    if shot_key(sequence, shot) not in tokens["shot"]:
        raise ValueError(f"unknown shot in {project.name}: {sequence}/{shot}")
    return {"project": project_token(project), "ep": ep_of_seq(tokens, sequence), "seq": sequence, "shot": shot}


def find_shot_file(project: Path, sequence: str, shot: str) -> Path:
    """The assembled shot, written or not. Raises ValueError when the project does not know the shot."""
    return layout.usd_entry_file(project, shot_tokens(project, sequence, shot))


def find_lines(project: Path, shot: FileTokens) -> dict[str, ShotLine]:
    """Every line that has a live version: those of the shot, the most advanced task first, then those it shares."""
    lines: dict[str, ShotLine] = {}
    for department, step in STEPS.items():
        lines.update(_department_lines(project, {**shot, "is_shot": True, "step": step}, department))
    for department in STEPS:
        lines.update(_shared_lines(project, shot, department))
    return {key: line for key, line in lines.items() if line.publishes.live() is not None}


def sequence_line(project: Path, entity: FileTokens, department: str) -> tuple[Path, str]:
    """Where the sequence of *entity* publishes *department*: the folder of its versions, the base of their names."""
    sequence = {key: value for key, value in entity.items() if key != "shot"}
    product = STEPS[department]
    base = get_base_name(build_product_filename(sequence, product))
    return layout.product_dir(project, sequence, product), base


def find_unread(project: Path, shot: FileTokens) -> list[Finding]:
    """The tasks of the shot that have published an alembic and no USD: the shot does not show them."""
    unread: list[Finding] = []
    for step in STEPS.values():
        for task in _published_tasks(project, {**shot, "is_shot": True, "step": step}):
            slots = {**shot, "is_shot": True, "step": step, "task": task, "variant": DEFAULT_VARIANT}
            live = live_dir(layout.variant_dir(project, slots))
            if any(live.glob("*.abc")) and not any(live.glob("*.usd*")):
                message = "published in alembic only, which the USD shot does not read: publish it in USD too"
                unread.append(Finding(Level.WARNING, "alembicOnly", f"{step}/{task}/{DEFAULT_VARIANT}", message))
    return unread


def render_file(project: Path, entity: FileTokens) -> Path:
    """`<shot>/usd/render/..._render.usda`. Not beside the shot: `put_in_place` would clear its casting."""
    base = get_base_name(build_product_filename(entity, PRODUCT_RENDER))
    return layout.product_dir(project, entity, PRODUCT_RENDER) / f"{base}.usda"


def find_render(project: Path, shot: FileTokens) -> tuple[tuple[Path, ...], list[Finding]]:
    """The render settings to stack on the shot, none before its first render or when they cannot be read."""
    file = render_file(project, shot)
    if not file.is_file():
        return (), []
    try:
        _open_layer(file)
    except UsdFileError as exc:
        return (), [Finding(Level.WARNING, "unreadable", str(file), f"the render settings are left out: {exc}")]
    return (file,), []


def _shared_lines(project: Path, shot: FileTokens, department: str) -> Iterator[tuple[str, ShotLine]]:
    folder, base = sequence_line(project, shot, department)
    for element in _elements(folder, base, department):
        key = "/".join(filter(None, ("sequence", STEPS[department], element)))
        yield key, ShotLine(department, PublishLine(folder, base, element), is_shared=True)


def _department_lines(project: Path, step: FileTokens, department: str) -> Iterator[tuple[str, ShotLine]]:
    for task in _published_tasks(project, step):
        content = _CAMERA if (department, task) == ("layout", _CAMERA) else department
        # `main` first: it is what the shot takes by itself.
        task_folder = layout.variant_dir(project, {**step, "task": task, "variant": DEFAULT_VARIANT}).parent
        for variant in sorted(_folders(task_folder), key=lambda name: (name != DEFAULT_VARIANT, name)):
            slots = {**step, "task": task, "variant": variant}
            folder, base = task_folder / variant, get_base_name(build_filename(slots))
            for element in _elements(folder, base, department):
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


def _elements(folder: Path, base: str, department: str) -> list[str]:
    """The elements that may have a live file in *folder*, from their names: `<base>_live_hero01.usd`.

    The last one has no name: it is the file of everything the task has published at once.
    """
    if department not in ELEMENT_DEPARTMENTS:
        return [""]
    prefix = f"{base}_{LIVE_LABEL}_"
    named = sorted({file.stem.removeprefix(prefix) for file in live_dir(folder).glob(f"{prefix}*.usd*")})
    return [*named, ""]


# ── Place in the shot ──────────────────────────────────────────────────────────


def element_paths(file: Path, element: str) -> list[str]:
    """Where *file* writes *element* in the shot, or every element it holds without a name. Raises UsdFileError.

    The name is never cut to guess the asset: the file itself tells, `/assets/char/hero01`.
    """
    found: list[str] = []
    layer = _open_layer(file)  # Its prims expire with it.
    pending = list(layer.rootPrims)
    while pending:
        prim = pending.pop(0)
        if _element_name(prim.path) == element or (not element and _is_element(prim.path)):
            found.append(str(prim.path))
        elif prim.path.pathElementCount < _DEEPEST_ELEMENT:
            pending.extend(prim.nameChildren)
    # Two prims with one name: the highest one is the element.
    return found[:1] if element else found


def _open_layer(file: Path) -> Sdf.Layer:
    try:
        layer = Sdf.Layer.OpenAsAnonymous(str(file))
    except Tf.ErrorException as exc:
        raise UsdFileError(f"{file} is not a readable USD file: {exc}") from exc
    if layer is None:
        raise UsdFileError(f"{file} is not a readable USD file")
    return layer


# `/sets/street/prop/lamp01`
_DEEPEST_ELEMENT = 4


def _element_name(path: Sdf.Path) -> str:
    """The name of an element, unique in the shot: that of its prim, after the one of its decor when it is in one."""
    names = str(path).strip("/").split("/")
    if names[0] == "sets" and len(names) == _DEEPEST_ELEMENT:
        # `streetLamp01`
        return f"{names[1]}{names[3][0].upper()}{names[3][1:]}"
    return names[-1]


def _is_element(path: Sdf.Path) -> bool:
    """True for `/assets/char/hero01`, `/sets/street/prop/lamp01` and `/fx/smoke01`."""
    depths = {"assets": 3, "sets": _DEEPEST_ELEMENT, "fx": 2}
    return path.pathElementCount == depths.get(path.GetPrefixes()[0].name)

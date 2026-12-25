"""Assemble the USD of a shot: its casting, and what each department has published for it.

Everything is read through `live/`, so that a publish reaches the shot without a rebuild. FLUX chooses what is loaded:
for each animated element the most advanced task, for the other departments every task. A person can choose another
version, or another task, for one line of the shot; the shot keeps that choice in its `customLayerData.flux`, with who
and why.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

from core.publish_store.live_pointer import utc_now
from core.publish_store.usd_pointer import read_usd_root_info
from flux_naming import layout
from flux_naming.naming import FileTokens
from flux_usd import BuildReport, Element, Finding, Level, ShotPlan, UsdFileError, build_shot

from features.usd import _assembling as assembling
from features.usd._assembling import Published, SoundBuild
from features.usd._shot_casting import Casting, read_casting
from features.usd._shot_lines import (
    ELEMENT_DEPARTMENTS,
    SEQUENCE_DECOR,
    SEQUENCE_LIGHT,
    ShotLine,
    element_paths,
    find_lines,
    find_render,
    find_shot_file,
    find_unread,
    shot_tokens,
)

# A shot without a range in the breakdown and without animation still opens.
_ONE_FRAME = (1.0, 1.0)


@dataclass(frozen=True)
class Choice:
    """A version that somebody chose for one line of a shot."""

    version: str
    """`vNNN`, or `live` to choose the task and still follow its publishes."""
    by: str
    reason: str
    at: str
    """ISO UTC."""


_Choices = dict[str, Choice]


@dataclass(frozen=True)
class ShotState:
    """What a shot says of itself.

    The keys are lines: step, task, variant and element, `anim/polish/main/hero01`, or `sequence/light`.
    """

    versions: dict[str, str] = field(default_factory=dict[str, str])
    """What the shot loads, and the version it was on the last time the shot was written."""
    chosen: _Choices = field(default_factory=dict[str, Choice])
    waiting: dict[str, str] = field(default_factory=dict[str, str])
    """Why a line is not on the version it should show, or why a copy (`hero01`) is left out."""


@dataclass(frozen=True)
class _Situation:
    """Everything a shot is built from: when it has changed at the end of a build, the build starts again."""

    state: ShotState | None
    casting: Casting
    lines: dict[str, ShotLine]
    live: dict[str, Published | None]
    render: tuple[Path, ...]
    """The render settings of the shot, once it has some."""
    unread: list[Finding]


def assemble_shot(project: Path, sequence: str, shot: str) -> BuildReport:
    """Write the shot again, and answer what was written and every problem found.

    No file means that nothing changed on disk. Raises ValueError when the project does not know the shot or when two
    copies would have one name, UsdFileError when a file cannot be written or when the present shot cannot be read.
    """
    return _assemble(project, shot_tokens(project, sequence, shot), lambda chosen: chosen)


def choose_shot_version(
    project: Path, sequence: str, shot: str, line: str, version: str, *, by: str, reason: str
) -> BuildReport:
    """Keep *line* of the shot on *version*, then assemble the shot.

    `live` chooses the task and follows its publishes: an animator shows the blocking again. It takes the place of the
    former choice for the same animated element. When no file is written, nothing was chosen. Raises like
    `assemble_shot`, and ValueError for a line that has published nothing or a version that it does not have.
    """
    tokens = shot_tokens(project, sequence, shot)
    lines = find_lines(project, tokens)
    if line not in lines:
        raise ValueError(f"nothing published in {line} for {sequence}/{shot}")
    if lines[line].load(version) is None:
        raise ValueError(f"{line} has no version {version}")
    choice = Choice(version, by, reason, utc_now())

    def choose(chosen: _Choices) -> _Choices:
        others = {key: other for key, other in chosen.items() if not _same_place(lines, key, line)}
        return {**others, line: choice}

    return _assemble(project, tokens, choose)


def release_shot_version(project: Path, sequence: str, shot: str, line: str) -> BuildReport:
    """Let FLUX choose again what *line* of the shot shows, then assemble the shot. Raises like `assemble_shot`."""

    def release(chosen: _Choices) -> _Choices:
        return {key: choice for key, choice in chosen.items() if key != line}

    return _assemble(project, shot_tokens(project, sequence, shot), release)


def shot_state(project: Path, sequence: str, shot: str) -> ShotState | None:
    """What the shot loads, what was chosen for it and what it waits for, None when it was never written."""
    return _read_state(find_shot_file(project, sequence, shot))


# ── What the shot loads ────────────────────────────────────────────────────────


def _look_around(project: Path, shot: FileTokens) -> _Situation:
    lines = find_lines(project, shot)
    render, unreadable = find_render(project, shot)
    return _Situation(
        state=_read_state(layout.usd_entry_file(project, shot)),
        casting=read_casting(project, shot["seq"], shot["shot"], SEQUENCE_DECOR in lines),
        lines=lines,
        live={key: line.publishes.live() for key, line in lines.items()},
        render=render,
        unread=[*find_unread(project, shot), *unreadable],
    )


def _sources(situation: _Situation, chosen: _Choices) -> tuple[dict[str, Published], list[Finding]]:
    """The file of each line that the shot loads, and the chosen versions that are gone."""
    sources: dict[str, Published] = {}
    gone: list[Finding] = []
    for key in _loaded_lines(situation, chosen):
        live = situation.live[key]
        choice = chosen.get(key)
        published = situation.lines[key].load(choice.version) if choice else live
        if choice and published is None:
            message = f"the version {choice.version} chosen by {choice.by} is gone: the live one is shown"
            gone.append(Finding(Level.WARNING, "versionGone", key, message))
        published = published or live
        if published is not None:
            sources[key] = published
    return sources, gone


def _loaded_lines(situation: _Situation, chosen: _Choices) -> Iterator[str]:
    """The lines to load, those of one department in the order of their strength."""
    lines = situation.lines
    animated: set[str] = set()
    for key in chosen:
        if key in lines and lines[key].replaces_others:
            animated.add(lines[key].publishes.element)

    for key, line in lines.items():
        # The light of the sequence stays on a shot that is filmed in another place.
        if line.is_shared and key != SEQUENCE_LIGHT and not situation.casting.uses_sequence:
            continue
        if key not in chosen:
            if not line.is_main or (line.replaces_others and line.publishes.element in animated):
                continue
            if line.replaces_others:
                animated.add(line.publishes.element)
        yield key


def _same_place(lines: Mapping[str, ShotLine], one: str, other: str) -> bool:
    """True when both lines cannot be loaded together."""
    if one == other:
        return True
    if one not in lines or not (lines[one].replaces_others and lines[other].replaces_others):
        return False
    return lines[one].publishes.element == lines[other].publishes.element


# ── Build ──────────────────────────────────────────────────────────────────────


def _assemble(project: Path, shot: FileTokens, choose: Callable[[_Choices], _Choices]) -> BuildReport:
    """Build the shot with its choices changed by *choose*, until nothing has moved during the build."""
    entry = layout.usd_entry_file(project, shot)
    while True:
        situation = _look_around(project, shot)
        chosen = choose(situation.state.chosen if situation.state else {})

        with assembling.staging_folder(entry) as staging:
            built = _build(project, entry.stem, situation, chosen, staging)
            report = built.report
            if not report.files:
                return report
            _write_state(Path(report.files[0]), ShotState(built.versions, chosen, built.waiting))

            def is_current(situation: _Situation = situation) -> bool:
                return _look_around(project, shot) == situation

            files = assembling.put_in_place(report.files, entry, is_current)
        if files is not None:
            return BuildReport(files, report.findings)


def _build(project: Path, stem: str, situation: _Situation, chosen: _Choices, staging: Path) -> SoundBuild:
    settings = assembling.project_settings(project)
    sources, gone = _sources(situation, chosen)
    frame_range, unknown_range = _frame_range(situation, sources)

    def build(used: Mapping[str, Published]) -> BuildReport:
        elements, misplaced = _elements(situation.lines, used)
        if misplaced:
            return BuildReport([], misplaced)
        plan = ShotPlan(
            file_stem=stem,
            frame_range=frame_range,
            copies=situation.casting.copies,
            layers=_layers(situation.lines, used, situation.render),
            elements=elements,
            **settings,
        )
        return build_shot(plan, staging)

    def instead(key: str, broken: Published) -> tuple[str, Published] | None:
        return _instead(situation, key, broken)

    built = assembling.build_around_broken(sources, build, instead)
    left_out = [*gone, *situation.casting.findings]
    built.report.findings.extend([*left_out, *unknown_range, *situation.unread])
    built.waiting.update({finding.where: f"{finding.code}: {finding.message}" for finding in left_out})
    return built


def _instead(situation: _Situation, key: str, broken: Published) -> tuple[str, Published] | None:
    """What to load in place of a file that cannot be: the last version of the line that could, else the task before."""
    line = situation.lines[key]
    version = situation.state.versions.get(key) if situation.state else None
    held = line.publishes.at(version) if version else None
    if held and held.file != broken.file:
        return key, held

    keys = list(situation.lines)
    for other_key in keys[keys.index(key) + 1 :]:
        published = situation.live[other_key]
        if situation.lines[other_key].is_main and _same_place(situation.lines, key, other_key) and published:
            return other_key, published
    return None


def _layers(
    lines: Mapping[str, ShotLine], used: Mapping[str, Published], render_settings: tuple[Path, ...]
) -> dict[str, tuple[Path, ...]]:
    """The files of each department about the whole shot, the render settings over all of them."""
    layers = {"render": render_settings}
    for key, published in used.items():
        line = lines[key]
        if line.department not in ELEMENT_DEPARTMENTS:
            layers[line.layer] = (*layers.get(line.layer, ()), published.file)
    return layers


def _elements(
    lines: Mapping[str, ShotLine], used: Mapping[str, Published]
) -> tuple[dict[str, tuple[Element, ...]], list[Finding]]:
    """The files of each department that works element by element, and those that cannot tell where they go."""
    elements: dict[str, tuple[Element, ...]] = {}
    misplaced: list[Finding] = []
    for key, published in used.items():
        line = lines[key]
        if line.department not in ELEMENT_DEPARTMENTS:
            continue
        try:
            paths = element_paths(published.content, line.publishes.element)
        except UsdFileError as exc:
            misplaced.append(Finding(Level.BLOCKING, "unreadable", str(published.file), str(exc)))
            continue
        if not paths:
            message = f"it does not hold {line.publishes.element or 'any element'} at its place in the shot"
            misplaced.append(Finding(Level.BLOCKING, "misplaced", str(published.file), message))
            continue

        placed = elements.get(line.layer, ())
        # The own file of an element is stronger than the one that holds them all.
        taken = {element.prim for element in placed} if line.layer == "animation" else set[str]()
        elements[line.layer] = (*placed, *(Element(path, published.file) for path in paths if path not in taken))
    return elements, misplaced


def _frame_range(situation: _Situation, sources: Mapping[str, Published]) -> tuple[tuple[float, float], list[Finding]]:
    """The frames of the breakdown, else those of the published animation."""
    if situation.casting.frame_range:
        return situation.casting.frame_range, []

    frames: list[float] = []
    for key, published in sources.items():
        if situation.lines[key].layer == "animation":
            info = read_usd_root_info(published.content)
            frames += [info[name] for name in ("startTimeCode", "endTimeCode") if name in info]
    frame_range = (min(frames), max(frames)) if frames else _ONE_FRAME
    message = f"the breakdown gives no frame range: {frame_range[0]:g}-{frame_range[1]:g} is used"
    return frame_range, [Finding(Level.WARNING, "noFrameRange", "", message)]


# ── State ──────────────────────────────────────────────────────────────────────


def _write_state(file: Path, state: ShotState) -> None:
    assembling.write_notes(file, asdict(state))


def _read_state(entry: Path) -> ShotState | None:
    notes = assembling.read_notes(entry)
    if notes is None:
        return None
    chosen = {key: Choice(**choice) for key, choice in notes["chosen"].items()}
    return ShotState(dict(notes["versions"]), chosen, dict(notes["waiting"]))

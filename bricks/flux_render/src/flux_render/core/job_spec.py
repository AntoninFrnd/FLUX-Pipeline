"""A Tractor job for a farm render: its spec, its checks and its Alfred script (pure, no Tractor import).

ADR 0015: the Tractor API is Python 2.7 and proprietary, it is only reached through the external bridge.
Both renderers go through husk on a published USD (Karma: BRAY_HdKarma, RenderMan: HdPrmanLoaderRendererPlugin).
Paths written in the job must be UNC or relative when the studio environment sets forbid_drive_letters
(jobs then run under a service account without drive letters).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime

RENDERER_DELEGATES: dict[str, str] = {
    "karma": "BRAY_HdKarma",
    "renderman": "HdPrmanLoaderRendererPlugin",
}
DENOISE_DIR = "denoised"

_DRIVE_LETTER = re.compile(r"^[A-Za-z]:")
_UNSAFE_TCL = re.compile(r"[{}\\\[\]$]")
_FRAME_TOKEN = re.compile(r"\$F(\d)")  # husk frame token, $F4 = 4 digits


class JobValidationError(ValueError):
    """Raised when a job cannot be sent to the farm as is."""


@dataclass
class RenderJobSpec:
    """Everything one farm job needs; validate_spec normalizes it in place."""

    title: str
    project: str  # Tractor "projects" attribute = the team (fair share key)
    user: str
    usd_path: str
    output_pattern: str  # e.g. //srv/flux/proj/shots/010/0010/render/render/main/v003/<name>.$F4.exr
    frame_start: int
    frame_end: int
    renderer: str = "karma"
    chunk_size: int = 5
    frame_step: int = 1
    priority: int = 100
    maxactive: int = 0  # 0 = no per-job cap
    service: str = ""  # Tractor service key expression, empty = any blade
    envkeys: list[str] = field(default_factory=list[str])
    husk: str = "husk"
    metadata: dict[str, str] = field(default_factory=dict[str, str])
    start_after: str = ""  # "YYYY-MM-DDTHH:MM" local time, empty = start now
    max_task_minutes: int = 0  # RemoteCmd -maxrunsecs: a chunk running longer is killed (error). 0 = no bound
    retry_exit_codes: list[int] = field(default_factory=list[int])  # RemoteCmd -retryrc: ready again on these codes
    # Freeze when the job starts (scheduled job): a first task writes usd_path from this
    # source with farm_scripts/flux_freeze_at_start.py, then the chunks render it. Empty = no such task.
    freeze_source: str = ""
    freeze_script: str = ""
    freeze_python: str = ""  # Tractor's python on the blades (local path, drive letter allowed)
    freeze_houdini: str = ""  # Houdini folder on the blades: the script runs again with its python
    # RenderSettings prim of the shot stage render layer, "" = husk's default.
    render_settings: str = ""
    # RenderMan denoise after the render: denoise_batch per chunk, once every chunk is rendered,
    # into <output dir>/denoised. The frames need RenderMan's denoise AOVs (set in Houdini).
    denoise: bool = False
    denoise_exe: str = ""  # denoise_batch on the blades (local path, drive letter allowed)
    denoise_tag: str = ""  # Tractor limit tag of the denoise commands (studio environment), "" = no -tags
    forbid_drive_letters: bool = False  # studio rule: refuse drive letter paths (not in simulation)
    denoise_crossframe: bool = True  # -cf: reads the neighbour frames, better in animation
    # Denoise an already rendered sequence (output_pattern = that sequence, $F<n> = frame padding): no husk task.
    denoise_only: bool = False


def after_clause(start_after: str) -> str:
    """Alfred '-after {month day hour:minute}' value (format validated on a real farm)."""
    try:
        when = datetime.strptime(start_after[:16], "%Y-%m-%dT%H:%M")
    except ValueError:
        raise JobValidationError(f"date de lancement invalide : '{start_after}' (attendu AAAA-MM-JJTHH:MM)") from None
    return f"{when.month} {when.day} {when.hour:02d}:{when.minute:02d}"


def is_drive_letter_path(path: str) -> bool:
    """True for X:/... paths, which the farm service account does not see."""
    return bool(_DRIVE_LETTER.match(path or ""))


def is_unc_path(path: str) -> bool:
    """True for //server/share/... or \\\\server\\share\\... paths."""
    return (path or "").startswith(("\\\\", "//"))


def validate_farm_path(path: str, what: str, strict: bool = True) -> str:
    """The path with forward slashes; drive letters refused unless not strict (simulation)."""
    if not path:
        raise JobValidationError(f"{what}: empty path")
    if strict and is_drive_letter_path(path):
        raise JobValidationError(
            f"{what}: drive letter path '{path}' is not visible from the farm service account, use a UNC path"
        )
    return path.replace("\\", "/")


def chunk_frames(start: int, end: int, size: int, step: int = 1) -> list[tuple[int, int]]:
    """Split [start, end] into inclusive (first, last) chunks of `size` frames."""
    if end < start:
        raise JobValidationError(f"frame range {start}-{end}: end before start")
    if size < 1 or step < 1:
        raise JobValidationError("chunk size and frame step must be >= 1")
    frames = list(range(start, end + 1, step))
    chunks: list[tuple[int, int]] = []
    for first in range(0, len(frames), size):
        last = min(first + size, len(frames)) - 1
        chunks.append((frames[first], frames[last]))
    return chunks


def husk_command(spec: RenderJobSpec, first: int, last: int) -> list[str]:
    """husk on frames first..last of the spec's USD."""
    count = (last - first) // spec.frame_step + 1
    # The settings of a shot name their engine: `--renderer` would replace Karma XPU by Karma CPU.
    engine = ["--renderer", RENDERER_DELEGATES[spec.renderer]]
    settings = ["--settings", spec.render_settings] if spec.render_settings else engine
    return [
        spec.husk,
        *settings,
        # Verbosity 1 + Alfred progress: ALF_PROGRESS lines, read by Tractor as the task's % done.
        "-Va1",
        "--frame", str(first),
        "--frame-count", str(count),
        "--frame-inc", str(spec.frame_step),
        "--make-output-path",
        "--output", spec.output_pattern,
        spec.usd_path,
    ]  # fmt: skip


def denoise_command(spec: RenderJobSpec, first: int, last: int) -> list[str]:
    """denoise_batch on frames first..last. Crossframe reads the whole range, denoises the chunk."""
    folder, _, name = spec.output_pattern.rpartition("/")
    frames = _FRAME_TOKEN.sub(lambda match: "#" * int(match.group(1)), name)
    cross = ["-cf", "--frame-include", f"{first}-{last}"] if spec.denoise_crossframe else []
    span = f"{spec.frame_start}-{spec.frame_end}" if spec.denoise_crossframe else f"{first}-{last}"
    return [spec.denoise_exe, "-p", "-t", *cross, "-o", f"{folder}/{DENOISE_DIR}", f"{folder}/{frames}", span]


def freeze_command(spec: RenderJobSpec) -> list[str]:
    """The freeze-at-start task: Tractor's python runs the script, which reruns itself with Houdini's."""
    return [spec.freeze_python, spec.freeze_script, "--houdini", spec.freeze_houdini, spec.freeze_source, spec.usd_path]


def validate_spec(spec: RenderJobSpec, strict: bool = True) -> RenderJobSpec:
    """Normalize *spec* in place and refuse what the farm would not run. Raises JobValidationError."""
    # Drive letters are refused only when the studio asks for it (and not in simulation).
    strict = strict and spec.forbid_drive_letters
    if spec.renderer not in RENDERER_DELEGATES:
        raise JobValidationError(f"unknown renderer '{spec.renderer}' (expected: {', '.join(RENDERER_DELEGATES)})")
    if spec.denoise_only:
        spec.denoise = True  # the sequence is already rendered: only the denoise tasks
    else:
        spec.usd_path = validate_farm_path(spec.usd_path, "USD", strict)
    spec.output_pattern = validate_farm_path(spec.output_pattern, "output", strict)
    if not spec.project:
        raise JobValidationError("missing Tractor project (team)")

    texts = [spec.title, spec.project, spec.user, spec.service, spec.husk, spec.usd_path, spec.output_pattern]
    if spec.freeze_source:
        texts += _check_freeze(spec, strict)
    if spec.denoise:
        texts.append(_check_denoise(spec))
    texts += spec.envkeys + list(spec.metadata.keys()) + list(spec.metadata.values())
    for text in texts:
        # $F4 is the only '$' allowed (husk frame token), it is protected by braces in Tcl.
        if _UNSAFE_TCL.search(text.replace("$F", "")):
            raise JobValidationError(f"unsupported character in '{text}' (braces, brackets, backslash, $)")

    chunk_frames(spec.frame_start, spec.frame_end, spec.chunk_size, spec.frame_step)
    if not isinstance(spec.max_task_minutes, int) or spec.max_task_minutes < 0:
        raise JobValidationError("max_task_minutes must be an integer >= 0 (0 = no bound)")
    for code in spec.retry_exit_codes:
        if not isinstance(code, int) or isinstance(code, bool) or code == 0:
            raise JobValidationError("retry exit codes must be non-zero integers (0 = success)")
    if spec.start_after:
        after_clause(spec.start_after)
    return spec


def _check_freeze(spec: RenderJobSpec, strict: bool) -> list[str]:
    spec.freeze_source = validate_farm_path(spec.freeze_source, "USD a geler", strict)
    spec.freeze_script = validate_farm_path(spec.freeze_script, "script de gel", strict)
    if not spec.freeze_python or not spec.freeze_houdini:
        raise JobValidationError("freeze at start: missing Tractor python or Houdini folder")
    spec.freeze_python = spec.freeze_python.replace("\\", "/")
    spec.freeze_houdini = spec.freeze_houdini.replace("\\", "/")
    return [spec.freeze_source, spec.freeze_script, spec.freeze_python, spec.freeze_houdini]


def _check_denoise(spec: RenderJobSpec) -> str:
    if spec.renderer != "renderman":
        raise JobValidationError(
            "denoise apres rendu : RenderMan seulement (Karma : denoiser dans ses reglages Houdini)"
        )
    if not spec.denoise_exe:
        raise JobValidationError("denoise apres rendu : chemin de denoise_batch sur les blades manquant")
    if len(_FRAME_TOKEN.findall(spec.output_pattern.rpartition("/")[2])) != 1 or spec.frame_step != 1:
        raise JobValidationError("denoise : sequence <nom>.$F4.exr (un numero d'image) et pas de frame 1 attendus")
    spec.denoise_exe = spec.denoise_exe.replace("\\", "/")
    return spec.denoise_exe


def tcl_word(value: str) -> str:
    """*value* braced as one Tcl word, the way Tractor job scripts quote titles and paths."""
    return "{" + value + "}"


def tcl_command(argv: list[str]) -> str:
    """*argv* as one braced Tcl command list, each argument with spaces braced on its own."""
    words: list[str] = []
    for argument in argv:
        if " " in argument or not argument:
            words.append(tcl_word(argument))
        else:
            words.append(argument)
    return "{" + " ".join(words) + "}"


def to_alf(spec: RenderJobSpec, strict: bool = True) -> str:
    """Alfred job script. Only documented Job / Task / RemoteCmd attributes are used."""
    spec = validate_spec(spec, strict)
    job_attrs = [f"-title {tcl_word(spec.title)}", f"-projects {tcl_word(spec.project)}", f"-priority {spec.priority}"]
    if spec.maxactive > 0:
        job_attrs.append(f"-maxactive {spec.maxactive}")
    if spec.start_after:
        job_attrs.append(f"-after {tcl_word(after_clause(spec.start_after))}")
    if spec.service:
        job_attrs.append(f"-service {tcl_word(spec.service)}")
    if spec.envkeys:
        job_attrs.append(f"-envkey {tcl_word(' '.join(spec.envkeys))}")
    if spec.metadata:
        # Values carry no braces (validate_spec), so the JSON braces stay balanced inside the Tcl word.
        job_attrs.append(f"-metadata {tcl_word(json.dumps(spec.metadata, sort_keys=True))}")

    service = f" -service {tcl_word(spec.service)}" if spec.service else ""
    if spec.denoise_only:
        lines = ["##AlfredToDo 3.0", "Job " + " ".join(job_attrs) + " -subtasks {"]
        lines += _denoise_tasks(spec, service, "    ")
        return "\n".join([*lines, "}"]) + "\n"

    staged = bool(spec.freeze_source or spec.denoise)
    if staged:
        # Steps in order: freeze, then the chunks (in parallel), then the denoise chunks (in parallel).
        job_attrs.append("-serialsubtasks 1")
    lines = ["##AlfredToDo 3.0", "Job " + " ".join(job_attrs) + " -subtasks {"]
    if spec.freeze_source:
        lines.append("    Task -title {gel au demarrage} -cmds {")
        lines.append(f"        RemoteCmd {tcl_command(freeze_command(spec))}{service}")
        lines.append("    }")
    pad = "    "
    if staged:
        lines.append("    Task -title {rendu} -subtasks {")
        pad = "        "

    # Render commands only: the freeze task is short and must never be retried blindly.
    render_opts = service
    if spec.max_task_minutes > 0:
        render_opts += f" -maxrunsecs {spec.max_task_minutes * 60}"
    if spec.retry_exit_codes:
        render_opts += f" -retryrc {tcl_word(' '.join(str(c) for c in spec.retry_exit_codes))}"
    for first, last in chunk_frames(spec.frame_start, spec.frame_end, spec.chunk_size, spec.frame_step):
        lines.append(f"{pad}Task -title {tcl_word(f'frames {first}-{last}')} -cmds {{")
        lines.append(f"{pad}    RemoteCmd {tcl_command(husk_command(spec, first, last))}{render_opts}")
        lines.append(f"{pad}}}")
    if staged:
        lines.append("    }")
    if spec.denoise:
        lines.append("    Task -title {denoise} -subtasks {")
        lines += _denoise_tasks(spec, service, "        ")
        lines.append("    }")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _denoise_tasks(spec: RenderJobSpec, service: str, pad: str) -> list[str]:
    """One denoise_batch task per chunk, tagged with the studio's denoise limit when it has one."""
    tags = f" -tags {tcl_word(spec.denoise_tag)}" if spec.denoise_tag else ""
    lines: list[str] = []
    for first, last in chunk_frames(spec.frame_start, spec.frame_end, spec.chunk_size, spec.frame_step):
        lines.append(f"{pad}Task -title {tcl_word(f'denoise {first}-{last}')} -cmds {{")
        lines.append(f"{pad}    RemoteCmd {tcl_command(denoise_command(spec, first, last))}{service}{tags}")
        lines.append(f"{pad}}}")
    return lines


def to_submission(spec: RenderJobSpec, strict: bool = True) -> dict[str, object]:
    """The job record written beside the .alf: the spec, its chunks and the script."""
    spec = validate_spec(spec, strict)
    return {
        "verb": "spool",
        "spec": asdict(spec),
        "chunks": chunk_frames(spec.frame_start, spec.frame_end, spec.chunk_size, spec.frame_step),
        "alf": to_alf(spec, strict),
    }

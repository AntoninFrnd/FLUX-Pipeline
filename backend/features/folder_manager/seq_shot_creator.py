# seq_shot_creator.py — create sequence and shot folders (ADR 0097), register seq / shot tokens.
#
#   shots/[{ep}/]{seq}/{shot}/{step}/        one {step} folder per shot step of the project
# Folders carry the bare numbers (010, 0020); the episode level exists only when the
# sequence belongs to an episode. {task} / {variant} / {version} folders come from a
# declared task or a publish.

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.logger import get_logger
from core.paths import ensure_dir
from core.tokens_store import add_token, load_tokens
from flux_naming import layout
from flux_naming.naming import format_ep, format_seq, format_shot, format_token, validate_token
from flux_naming.tokens import ep_of_seq, shot_key, shots_of_seq
from features.folder_manager.houdini_render_scene import create_sequence_render_scene_async

log = get_logger(__name__)


# ── labels ────────────────────────────────────────────────────────────────────

def _number(label: str) -> int | None:
    return int(label) if str(label).isdigit() else None


def seq_label_for(project_path: Path, number: int) -> str:
    """Existing seq token with this number (any width), else a new padded label."""
    for key in load_tokens(project_path).get("seq", {}):
        if _number(key) == number:
            return key
    return format_seq(number)


def shot_label_for(project_path: Path, seq_label: str, number: int) -> str:
    """Existing shot of *seq_label* with this number (any width), else a new padded label."""
    for shot in shots_of_seq(load_tokens(project_path), seq_label):
        if _number(shot) == number:
            return shot
    return format_shot(number)


def _ep_label(ep: int | str | None) -> str | None:
    if ep is None or ep == "":
        return None
    return format_ep(ep) if str(ep).isdigit() else str(ep)


# ── sequences ─────────────────────────────────────────────────────────────────

def _ensure_sequence(project_path: Path, seq_label: str, ep: str | None) -> tuple[Path, bool]:
    """Create shots/[ep/]seq and its tokens when missing. Returns (path, created)."""
    tokens = load_tokens(project_path)
    known_ep = ep_of_seq(tokens, seq_label)
    if seq_label in tokens.get("seq", {}) and ep and known_ep != ep:
        raise ValueError(f"Sequence {seq_label} belongs to episode {known_ep or '(none)'}, not {ep}")
    ep = ep or known_ep
    seq_path = layout.seq_root(project_path, seq_label, ep)
    created = not seq_path.exists()
    ensure_dir(seq_path)
    if ep:
        add_token(project_path, "ep", ep)
    if seq_label not in tokens.get("seq", {}):
        add_token(project_path, "seq", seq_label, ep)
    return seq_path, created


def create_sequence(project_path: Path, seq_number: int, *, ep: int | str | None = None,
                    seq_label: str | None = None) -> Path:
    """Create shots/[{ep}/]{seq}/ and register the seq token (and its episode).

    Raises FileExistsError if it already exists.
    """
    seq_label = seq_label or seq_label_for(project_path, seq_number)
    ep_label = _ep_label(ep)
    if layout.seq_root(project_path, seq_label, ep_label or ep_of_seq(load_tokens(project_path), seq_label)).exists():
        raise FileExistsError(f"Sequence '{seq_label}' already exists")
    seq_path, _ = _ensure_sequence(project_path, seq_label, ep_label)
    # ADR 0038: no sequence USD layer or light rig; the render scene of the sequence
    # (ADR 0037) is built in the background.
    create_sequence_render_scene_async(project_path, seq_label)
    log.info("Sequence created: %s", seq_path)
    return seq_path


# ── shots ─────────────────────────────────────────────────────────────────────

def shot_path_of(project_path: Path, seq_label: str, shot_label: str) -> Path:
    """shots/[{ep}/]{seq}/{shot} with the episode the seq token records."""
    ep = ep_of_seq(load_tokens(project_path), seq_label)
    return layout.shot_root(project_path, seq_label, shot_label, ep)


def shot_step_dirs(project_path: Path, seq_label: str, shot_label: str) -> list[Path]:
    """The {step} folder of every shot step of the project (step_shot tokens)."""
    shot_path = shot_path_of(project_path, seq_label, shot_label)
    return [shot_path / step for step in load_tokens(project_path).get("step_shot", [])]


def ensure_shot_base(project_path: Path, seq_label: str, shot_label: str) -> list[Path]:
    """The one folder base of a shot (Folder Manager and Production alike): the shot folder
    and its step folders. Create-only; returns what was created."""
    created = []
    shot_path = shot_path_of(project_path, seq_label, shot_label)
    for folder in [shot_path] + shot_step_dirs(project_path, seq_label, shot_label):
        if not folder.exists():
            ensure_dir(folder)
            created.append(folder)
    return created


def create_shot(project_path: Path, seq_number: int, shot_number: int, *,
                ep: int | str | None = None, seq_label: str | None = None,
                shot_label: str | None = None) -> Path:
    """Create shots/[{ep}/]{seq}/{shot}/ with its step folders (parent sequence included).

    Raises FileExistsError if the shot already exists.
    """
    seq_label = seq_label or seq_label_for(project_path, seq_number)
    shot_label = shot_label or shot_label_for(project_path, seq_label, shot_number)
    seq_path, _ = _ensure_sequence(project_path, seq_label, _ep_label(ep))
    shot_path = seq_path / shot_label
    if shot_path.exists():
        raise FileExistsError(f"Shot '{shot_label}' already exists at {shot_path}")
    add_token(project_path, "shot", shot_key(seq_label, shot_label))
    ensure_shot_base(project_path, seq_label, shot_label)
    # ADR 0020: the shot stage exists from the start.
    _write_shot_stage(project_path, seq_label, shot_label)
    log.info("Shot created: %s", shot_path)
    return shot_path


def _write_shot_stage(project_path: Path, seq_label: str, shot_label: str) -> None:
    try:
        from features.usd.api import write_stage

        write_stage(project_path, seq_label, shot_label)
    except Exception as exc:  # noqa: BLE001 - the folder stands even without a stage
        log.warning("Shot stage not written for %s/%s: %s", seq_label, shot_label, exc)


def shot_task_dir(project_path: Path, seq_label: str, shot_label: str, step: str,
                  task: str | None = None) -> Path | None:
    """.../{shot}/{step}[/{task}], None when *step* is not a shot step of the project."""
    tokens = load_tokens(project_path)
    step = format_token(step)
    if step not in tokens.get("step_shot", []):
        return None
    folder = shot_path_of(project_path, seq_label, shot_label) / step
    if task:
        task = format_token(task)
        if validate_token(task):
            return None
        folder = folder / task
    return folder


def update_sequence(
    project_path: Path,
    seq_number: int,
    shots: list[dict[str, Any]] | None = None,
    *,
    ep: int | str | None = None,
    seq_label: str | None = None,
    counts: dict[str, int] | None = None,
) -> Path:
    """Idempotent version of create_sequence + create_shot for Production.

    *shots*: ``[{"number": int, "label": str?, "steps": [{"step": str, "tasks": [str]}]}]``.
    Ensures the sequence, each shot with its step folders, and each declared
    {step}/{task} folder. Never overwrites or deletes. When *counts* is given, the folders
    really created are added under ``sequences`` / ``shots`` / ``steps`` / ``tasks``.
    """
    tally = {"sequences": 0, "shots": 0, "steps": 0, "tasks": 0}
    seq_label = seq_label or seq_label_for(project_path, seq_number)
    seq_path, new_seq = _ensure_sequence(project_path, seq_label, _ep_label(ep))
    tally["sequences"] += int(new_seq)

    for shot in shots or []:
        n = shot.get("number")
        if n is None:
            continue
        shot_label = shot.get("label") or shot_label_for(project_path, seq_label, int(n))
        shot_path = seq_path / shot_label
        if not shot_path.exists():
            tally["shots"] += 1
        add_token(project_path, "shot", shot_key(seq_label, shot_label))
        base = ensure_shot_base(project_path, seq_label, shot_label)
        tally["steps"] += sum(1 for p in base if p != shot_path)
        for entry in shot.get("steps", []) or []:
            for task in entry.get("tasks", []) or []:
                folder = shot_task_dir(project_path, seq_label, shot_label, entry.get("step", ""), task)
                if folder is not None and not folder.exists():
                    ensure_dir(folder)
                    tally["tasks"] += 1

    if new_seq:
        # After the shots: the render scene gets one block per shot (ADR 0037).
        create_sequence_render_scene_async(project_path, seq_label)
    if counts is not None:
        for key, value in tally.items():
            counts[key] = counts.get(key, 0) + value
    return seq_path


def list_sequences(project_path: Path) -> list[str]:
    """Sorted seq tokens."""
    return sorted(load_tokens(project_path).get("seq", {}))


def list_shots(project_path: Path, seq_number: int | None = None) -> list[str]:
    """Sorted "seq/shot" keys, optionally of a single sequence."""
    shots = sorted(load_tokens(project_path).get("shot", {}))
    if seq_number is None:
        return shots
    prefix = seq_label_for(project_path, seq_number) + "/"
    return [s for s in shots if s.startswith(prefix)]

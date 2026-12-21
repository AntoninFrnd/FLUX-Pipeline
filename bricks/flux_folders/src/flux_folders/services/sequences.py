"""Sequence and shot folders (ADR 0097) and their seq / shot tokens.

  shots/[{ep}/]{seq}/{shot}/{step}/        one {step} folder per shot step of the project
Folders carry the bare numbers (010, 0020); the episode level exists only when the sequence belongs to an episode.
{task} / {variant} / {version} folders come from a declared task or a publish. A new sequence gets its render scene
in the background (ADR 0037), a new shot its stage (ADR 0020): both through the pipe's ports.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from flux_naming import layout
from flux_naming.naming import format_ep, format_seq, format_shot, format_token, validate_token
from flux_naming.tokens import ep_of_seq, shot_key, shots_of_seq
from flux_runtime.logs import get_logger

from flux_folders.core.ports import JsonObject, RenderSceneStarter, ShotStageWriter, TokenStore

log = get_logger(__name__)


class Sequences:
    """The sequences and shots of a project."""

    def __init__(
        self, tokens: TokenStore, start_render_scene: RenderSceneStarter, write_shot_stage: ShotStageWriter
    ) -> None:
        self._tokens = tokens
        self._start_render_scene = start_render_scene
        self._write_shot_stage = write_shot_stage

    def seq_label_for(self, project_path: Path, number: int) -> str:
        """Existing seq token with this number (any width), else a new padded label."""
        for key in cast("dict[str, object]", self._tokens.load(project_path).get("seq", {})):
            if _number(key) == number:
                return key
        return format_seq(number)

    def shot_label_for(self, project_path: Path, seq_label: str, number: int) -> str:
        """Existing shot of *seq_label* with this number (any width), else a new padded label."""
        for shot in shots_of_seq(self._tokens.load(project_path), seq_label):
            if _number(shot) == number:
                return shot
        return format_shot(number)

    def create_sequence(
        self, project_path: Path, seq_number: int, *, ep: int | str | None = None, seq_label: str | None = None
    ) -> Path:
        """Create shots/[{ep}/]{seq}/ and register the seq token (and its episode); FileExistsError when there."""
        seq_label = seq_label or self.seq_label_for(project_path, seq_number)
        ep_label = _ep_label(ep) or ep_of_seq(self._tokens.load(project_path), seq_label)
        if layout.seq_root(project_path, seq_label, ep_label).exists():
            raise FileExistsError(f"Sequence '{seq_label}' already exists")
        seq_path, _ = self._ensure_sequence(project_path, seq_label, _ep_label(ep))
        # ADR 0038: no sequence USD layer or light rig; the render scene of the sequence is built in the background.
        self._start_render_scene(project_path, seq_label)
        log.info("Sequence created: %s", seq_path)
        return seq_path

    def shot_path_of(self, project_path: Path, seq_label: str, shot_label: str) -> Path:
        """shots/[{ep}/]{seq}/{shot} with the episode the seq token records."""
        ep = ep_of_seq(self._tokens.load(project_path), seq_label)
        return layout.shot_root(project_path, seq_label, shot_label, ep)

    def shot_step_dirs(self, project_path: Path, seq_label: str, shot_label: str) -> list[Path]:
        """The {step} folder of every shot step of the project (step_shot tokens)."""
        shot_path = self.shot_path_of(project_path, seq_label, shot_label)
        steps = cast("list[str]", self._tokens.load(project_path).get("step_shot", []))
        return [shot_path / step for step in steps]

    def ensure_shot_base(self, project_path: Path, seq_label: str, shot_label: str) -> list[Path]:
        """The one folder base of a shot (Folder Manager and Production alike): the shot folder and its step folders.
        Create-only; returns what was created."""
        created: list[Path] = []
        shot_path = self.shot_path_of(project_path, seq_label, shot_label)
        for folder in [shot_path, *self.shot_step_dirs(project_path, seq_label, shot_label)]:
            if not folder.exists():
                folder.mkdir(parents=True, exist_ok=True)
                created.append(folder)
        return created

    def create_shot(
        self,
        project_path: Path,
        seq_number: int,
        shot_number: int,
        *,
        ep: int | str | None = None,
        seq_label: str | None = None,
        shot_label: str | None = None,
    ) -> Path:
        """Create shots/[{ep}/]{seq}/{shot}/ with its step folders (parent sequence included); FileExistsError when
        the shot already exists."""
        seq_label = seq_label or self.seq_label_for(project_path, seq_number)
        shot_label = shot_label or self.shot_label_for(project_path, seq_label, shot_number)
        seq_path, _ = self._ensure_sequence(project_path, seq_label, _ep_label(ep))
        shot_path = seq_path / shot_label
        if shot_path.exists():
            raise FileExistsError(f"Shot '{shot_label}' already exists at {shot_path}")

        self._tokens.add(project_path, "shot", shot_key(seq_label, shot_label))
        self.ensure_shot_base(project_path, seq_label, shot_label)
        # ADR 0020: the shot stage exists from the start; the folder stands even without it.
        try:
            self._write_shot_stage(project_path, seq_label, shot_label)
        except Exception as exc:  # noqa: BLE001  the pipe's USD layer never breaks the folder
            log.warning("Shot stage not written for %s/%s: %s", seq_label, shot_label, exc)
        log.info("Shot created: %s", shot_path)
        return shot_path

    def shot_task_dir(
        self, project_path: Path, seq_label: str, shot_label: str, step: str, task: str | None = None
    ) -> Path | None:
        """.../{shot}/{step}[/{task}], None when *step* is not a shot step of the project or *task* is invalid."""
        step = format_token(step)
        if step not in self._tokens.load(project_path).get("step_shot", []):
            return None
        folder = self.shot_path_of(project_path, seq_label, shot_label) / step
        if task:
            task = format_token(task)
            if validate_token(task):
                return None
            folder = folder / task
        return folder

    def update_sequence(
        self,
        project_path: Path,
        seq_number: int,
        shots: list[JsonObject] | None = None,
        *,
        ep: int | str | None = None,
        seq_label: str | None = None,
        counts: dict[str, int] | None = None,
    ) -> Path:
        """Idempotent create_sequence + create_shot for Production.

        *shots*: ``[{"number": int, "label": str?, "steps": [{"step": str, "tasks": [str]}]}]``. Ensures the
        sequence, each shot with its step folders, and each declared {step}/{task} folder. Never overwrites or
        deletes. When *counts* is given, the folders really created are added under ``sequences`` / ``shots`` /
        ``steps`` / ``tasks``.
        """
        tally = {"sequences": 0, "shots": 0, "steps": 0, "tasks": 0}
        seq_label = seq_label or self.seq_label_for(project_path, seq_number)
        seq_path, new_seq = self._ensure_sequence(project_path, seq_label, _ep_label(ep))
        tally["sequences"] += int(new_seq)

        for shot in shots or []:
            number = shot.get("number")
            if number is None:
                continue
            shot_label = str(shot.get("label") or "") or self.shot_label_for(
                project_path, seq_label, int(cast("int", number))
            )
            shot_path = seq_path / shot_label
            if not shot_path.exists():
                tally["shots"] += 1
            self._tokens.add(project_path, "shot", shot_key(seq_label, shot_label))
            base = self.ensure_shot_base(project_path, seq_label, shot_label)
            tally["steps"] += sum(1 for folder in base if folder != shot_path)
            tally["tasks"] += self._ensure_task_folders(project_path, seq_label, shot_label, shot.get("steps"))

        if new_seq:
            # After the shots: the render scene gets one block per shot (ADR 0037).
            self._start_render_scene(project_path, seq_label)
        if counts is not None:
            for key, value in tally.items():
                counts[key] = counts.get(key, 0) + value
        return seq_path

    def sequences(self, project_path: Path) -> list[str]:
        """Sorted seq tokens."""
        return sorted(cast("dict[str, object]", self._tokens.load(project_path).get("seq", {})))

    def shots(self, project_path: Path, seq_number: int | None = None) -> list[str]:
        """Sorted "seq/shot" keys, optionally of a single sequence."""
        keys = sorted(cast("dict[str, object]", self._tokens.load(project_path).get("shot", {})))
        if seq_number is None:
            return keys
        prefix = self.seq_label_for(project_path, seq_number) + "/"
        return [key for key in keys if key.startswith(prefix)]

    def _ensure_sequence(self, project_path: Path, seq_label: str, ep: str | None) -> tuple[Path, bool]:
        """Create shots/[ep/]seq and its tokens when missing; (path, created)."""
        tokens = self._tokens.load(project_path)
        known_ep = ep_of_seq(tokens, seq_label)
        known = seq_label in tokens.get("seq", {})
        if known and ep and known_ep != ep:
            raise ValueError(f"Sequence {seq_label} belongs to episode {known_ep or '(none)'}, not {ep}")

        ep = ep or known_ep
        seq_path = layout.seq_root(project_path, seq_label, ep)
        created = not seq_path.exists()
        seq_path.mkdir(parents=True, exist_ok=True)
        if ep:
            self._tokens.add(project_path, "ep", ep)
        if not known:
            self._tokens.add(project_path, "seq", seq_label, ep)
        return seq_path, created

    def _ensure_task_folders(self, project_path: Path, seq_label: str, shot_label: str, steps: object) -> int:
        """Create the declared {step}/{task} folders of a shot; how many were created."""
        created = 0
        for entry in cast("list[JsonObject]", steps or []):
            for task in cast("list[str]", entry.get("tasks", []) or []):
                step = str(entry.get("step", ""))
                folder = self.shot_task_dir(project_path, seq_label, shot_label, step, task)
                if folder is not None and not folder.exists():
                    folder.mkdir(parents=True, exist_ok=True)
                    created += 1
        return created


def _number(label: str) -> int | None:
    return int(label) if str(label).isdigit() else None


def _ep_label(ep: int | str | None) -> str | None:
    if ep is None or ep == "":
        return None
    return format_ep(ep) if str(ep).isdigit() else str(ep)

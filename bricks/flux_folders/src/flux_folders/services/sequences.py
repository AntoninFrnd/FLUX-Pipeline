"""Sequence and shot folders (ADR 0097) and their seq / shot tokens.

  shots/[{ep}/]{seq}/{shot}/
Folders carry the bare numbers (010, 0020); the episode level exists only when the sequence belongs to an episode.
A new shot is empty: a {step}, a {task} or usd/ is born with a publish, a saved work or by hand (ADR 0103). A new
sequence gets its render scene in the background (ADR 0037), through the pipe's port.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from flux_naming import layout
from flux_naming.naming import format_ep, format_seq, format_shot
from flux_naming.tokens import ep_of_seq, shot_key, shots_of_seq
from flux_runtime.logs import get_logger

from flux_folders.core.ports import JsonObject, RenderSceneStarter, TokenStore

log = get_logger(__name__)


class Sequences:
    """The sequences and shots of a project."""

    def __init__(self, tokens: TokenStore, start_render_scene: RenderSceneStarter) -> None:
        self._tokens = tokens
        self._start_render_scene = start_render_scene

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
        # No sequence USD layer or light rig; the render scene of the sequence is built in the background.
        self._start_render_scene(project_path, seq_label)
        log.info("Sequence created: %s", seq_path)
        return seq_path

    def shot_path_of(self, project_path: Path, seq_label: str, shot_label: str) -> Path:
        """shots/[{ep}/]{seq}/{shot} with the episode the seq token records."""
        ep = ep_of_seq(self._tokens.load(project_path), seq_label)
        return layout.shot_root(project_path, seq_label, shot_label, ep)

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
        """Create shots/[{ep}/]{seq}/{shot}/ (parent sequence included); FileExistsError when it already exists."""
        seq_label = seq_label or self.seq_label_for(project_path, seq_number)
        shot_label = shot_label or self.shot_label_for(project_path, seq_label, shot_number)
        seq_path, _ = self._ensure_sequence(project_path, seq_label, _ep_label(ep))
        shot_path = seq_path / shot_label
        if shot_path.exists():
            raise FileExistsError(f"Shot '{shot_label}' already exists at {shot_path}")

        self._tokens.add(project_path, "shot", shot_key(seq_label, shot_label))
        shot_path.mkdir(parents=True)
        log.info("Shot created: %s", shot_path)
        return shot_path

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

        *shots*: ``[{"number": int, "label": str?}]``. Ensures the sequence and each shot. Never overwrites or deletes.
        When *counts* is given, the folders really created are added under ``sequences`` / ``shots``.
        """
        tally = {"sequences": 0, "shots": 0}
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
            self._tokens.add(project_path, "shot", shot_key(seq_label, shot_label))
            if not shot_path.exists():
                shot_path.mkdir(parents=True)
                tally["shots"] += 1

        if new_seq:
            # After the shots: the render scene gets one block per shot.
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


def _number(label: str) -> int | None:
    return int(label) if str(label).isdigit() else None


def _ep_label(ep: int | str | None) -> str | None:
    if ep is None or ep == "":
        return None
    return format_ep(ep) if str(ep).isdigit() else str(ep)

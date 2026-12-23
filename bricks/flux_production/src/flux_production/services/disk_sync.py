"""Put the planning on disk: every asset / sequence / shot it declares gets its folder. CREATE-ONLY.

A declared step or task stays in production.json: its folder is born with a publish, a saved work or by hand
(ADR 0103).

This is the Production -> disk half of the two-way sync (the disk -> Production half runs at read time: disk
scan + reconcile). It runs after each save of production.json (ADR 0097 layout, flux_naming.layout).

SAFEGUARD CONTRACT (critical): this can only ADD folders. It never deletes, moves, empties, renames or
overwrites anything on disk; the folder manager it calls is additive too. A planning edit can therefore never
destroy data: renaming an asset creates the new folder and LEAVES the old one. Deletion is a separate,
explicit operation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flux_naming import layout
from flux_naming.constants import SHOTS_DIR
from flux_runtime.logs import get_logger

from flux_production.core.ports import Document, ProjectFolders, listed

Counts = dict[str, int]

# Where the shots of an old project live.
OLD_SHOTS_DIR = "shot"

log = get_logger(__name__)


def row_steps(row: Document) -> list[str]:
    """Step tokens of a planning row: its step_tokens, else its name."""
    tokens = [step for step in listed(row.get("step_tokens")) if step]
    if tokens:
        return tokens
    return [row["name"]] if row.get("name") else []


class DiskSync:
    """Production -> disk, through the pipe's folder manager."""

    def __init__(self, folders: ProjectFolders) -> None:
        self._folders = folders

    def sync_production_to_disk(self, project_path: Path, production: Document) -> Counts:
        """Ensure every entity of *production* exists on disk; return the folders created by this call.

        Counts {"assets", "sequences", "shots"} (0 everywhere on a no-op; for the log only).
        One bad entity never aborts the whole sync.
        """
        project_path = Path(project_path)
        created: Counts = {"assets": 0, "sequences": 0, "shots": 0}

        for asset in production.get("assets", []):
            try:
                created["assets"] += int(self._sync_asset(project_path, asset))
            except Exception as exc:  # noqa: BLE001  one asset must never abort the sync
                log.warning("sync_asset failed for %r: %s", asset.get("name"), exc)

        shots_by_seq = _shots_by_sequence(production)
        sequences: list[Document] = production.get("sequences", [])
        if sequences and _has_old_shot_tree(project_path):
            log.warning("%s still has its old shot/ folder: sequences not created in shots/", project_path.name)
            sequences = []
        for sequence in sequences:
            seq_name = str(sequence.get("name") or "")
            if not seq_name.isdigit():
                continue
            try:
                shots = shots_by_seq.get(seq_name, [])
                self._folders.update_sequence(project_path, int(seq_name), shots, seq_label=seq_name, counts=created)
            except Exception as exc:  # noqa: BLE001  one sequence must never abort the sync
                log.warning("sync sequence %r failed: %s", seq_name, exc)

        if any(created.values()):
            log.info("Production→disk sync (%s): %s", project_path.name, created)
        return created

    def _sync_asset(self, project_path: Path, asset: Document) -> bool:
        """Create an asset root when missing; True when created."""
        type_, name = asset.get("type") or "", asset.get("name") or ""
        if not type_ or not name or layout.asset_root(project_path, type_, name).exists():
            return False
        try:
            self._folders.create_asset(project_path, type_, name)
        except ValueError as exc:
            # Unknown type, or a name of another type: not an asset root.
            log.warning("Production asset %s/%s not created: %s", type_, name, exc)
            return False
        return True


def _has_old_shot_tree(project_path: Path) -> bool:
    """True for a project still on shot/: a shots/ beside it would split its sequences in two."""
    return (project_path / OLD_SHOTS_DIR).is_dir() and not (project_path / SHOTS_DIR).exists()


def _shots_by_sequence(production: Document) -> dict[str, list[dict[str, Any]]]:
    """{sequence name: [{"number", "label"}]} of the numbered shots, what update_sequence takes."""
    sequences = {sequence.get("id"): sequence for sequence in production.get("sequences", [])}
    shots_by_seq: dict[str, list[dict[str, Any]]] = {}

    for shot in production.get("shots", []):
        sequence = sequences.get(shot.get("seq_id"))
        name = str(shot.get("name") or "")
        if not sequence or not name.isdigit():
            continue
        shots_by_seq.setdefault(sequence.get("name", ""), []).append({"number": int(name), "label": name})

    return shots_by_seq

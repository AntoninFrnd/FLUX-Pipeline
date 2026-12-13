# sync.py — materialize Production planning entities onto disk. CREATE-ONLY.
#
# This closes the Production → Disk half of the bidirectional sync (the Disk →
# Production half already runs at GET time via disk_scan + reconcile). Whenever
# production.json is saved, every asset / sequence / shot / step / task it
# declares is ensured to exist on disk (ADR 0097 layout, flux_naming.layout).
#
# ── SAFEGUARD CONTRACT (critical) ────────────────────────────────────────────
# This module can only ADD folders. It NEVER deletes, moves, empties, renames or
# overwrites anything on disk. Every filesystem call it makes is ensure_dir() on
# a folder path — there is no unlink / rmtree / rename / replace / copy anywhere
# in this file. A Production edit can therefore never destroy on-disk data:
#   * renaming an asset creates the new folder and LEAVES the old one untouched;
#   * removing a step in Production leaves its disk folder in place;
#   * a step / task folder is only ever created when missing.
# Deletion is a separate, explicit user operation — it must never be a side
# effect of a create/sync.

from __future__ import annotations

from pathlib import Path

from core.logger import get_logger
from core.paths import ensure_dir
from flux_naming import layout
from flux_naming.constants import RESERVED_DIRS, RESERVED_TASK_DIRS
from flux_naming.naming import validate_token
from features.folder_manager.api import create_asset
from features.folder_manager.api import update_sequence

log = get_logger(__name__)


def _valid(value: str, reserved: frozenset[str]) -> bool:
    return bool(value) and validate_token(value) is None and value not in reserved


def row_steps(row: dict) -> list[str]:
    """Step tokens of a planning row: its step_tokens, else its name."""
    return [t for t in (row.get("step_tokens") or []) if t] or ([row["name"]] if row.get("name") else [])


def sync_production_to_disk(project_path: Path, production: dict) -> dict:
    """Ensure every entity declared in *production* exists on disk. Create-only.

    Returns a summary ``{"assets", "sequences", "shots", "steps", "tasks"}``
    counting the folders really created by this call (0 everywhere on a no-op;
    used for logging only). Never raises for a single bad entity — each is guarded
    so one failure cannot abort the whole sync.
    """
    project_path = Path(project_path)
    created = {"assets": 0, "sequences": 0, "shots": 0, "steps": 0, "tasks": 0}

    for asset in production.get("assets", []):
        try:
            for k, v in _sync_asset(project_path, asset).items():
                created[k] += v
        except Exception as exc:  # noqa: BLE001 — never let one asset abort the sync
            log.warning("sync_asset failed for %r: %s", asset.get("name"), exc)

    # Sequences + shots + their step/task folders reuse update_sequence, itself
    # strictly additive (ensure_dir only).
    shots_by_seq: dict[str, list[dict]] = {}
    seq_by_id = {s.get("id"): s for s in production.get("sequences", [])}
    for shot in production.get("shots", []):
        seq = seq_by_id.get(shot.get("seq_id"))
        name = str(shot.get("name") or "")
        if not seq or not name.isdigit():
            continue
        steps = []
        for row in shot.get("steps", []):
            tokens = row_steps(row)
            if tokens:
                steps.append({"step": tokens[0],
                              "tasks": [t for t in row.get("known_tasks") or [] if t not in RESERVED_TASK_DIRS]})
        shots_by_seq.setdefault(seq.get("name", ""), []).append(
            {"number": int(name), "label": name, "steps": steps})

    for seq in production.get("sequences", []):
        seq_name = str(seq.get("name") or "")
        if not seq_name.isdigit():
            continue
        try:
            update_sequence(project_path, int(seq_name), shots_by_seq.get(seq_name, []),
                            seq_label=seq_name, counts=created)
        except Exception as exc:  # noqa: BLE001
            log.warning("sync sequence %r failed: %s", seq_name, exc)

    if any(created.values()):
        log.info("Production→disk sync (%s): %s", project_path.name, created)
    return created


def _sync_asset(project_path: Path, asset: dict) -> dict:
    """Create (only-if-missing) an asset root and its step / task folders."""
    created = {"assets": 0, "steps": 0, "tasks": 0}
    type_, name = asset.get("type") or "", asset.get("name") or ""
    if not type_ or not name:
        return created

    root = layout.asset_root(project_path, type_, name)
    if not root.exists():
        try:
            create_asset(project_path, type_, name)
        except ValueError as exc:   # unknown type, name of another type: not an asset root
            log.warning("Production asset %s/%s not created: %s", type_, name, exc)
            return created
        created["assets"] += 1

    for row in asset.get("steps", []):
        for step in row_steps(row):
            if not _valid(step, RESERVED_DIRS):
                continue
            step_dir = root / step
            if not step_dir.exists():
                ensure_dir(step_dir)
                created["steps"] += 1
            for task in row.get("known_tasks") or []:
                if not _valid(task, RESERVED_TASK_DIRS):
                    continue
                task_dir = step_dir / task
                if not task_dir.exists():
                    ensure_dir(task_dir)
                    created["tasks"] += 1
    return created

"""Archive the folder of a planning entity, drop its tokens, and keep the planning in step with the disk.

The logical entity leaves production.json AFTER a successful archive, so the create-only Production -> disk sync
cannot recreate the folder from a still-present entity.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from flux_runtime.files import path_exists_safe
from flux_runtime.logs import get_logger

from flux_production.core.entity_paths import normalize_rel, resolve_entity_rel, token_keys_under
from flux_production.core.ports import Document, TokenBook
from flux_production.core.tombstones import remove_entity
from flux_production.infrastructure.entity_folders import archive_folder

log = get_logger(__name__)


class EntityArchive:
    """Archive operations of one artist (*user* names the archive folders) over the project's tokens."""

    def __init__(self, tokens: TokenBook, user: str) -> None:
        self._tokens = tokens
        self._user = user

    def resolve_entity_rel(
        self, project_path: Path, kind: str, type_: str = "", name: str = "", seq: str = "", shot: str = ""
    ) -> str | None:
        """Project-relative folder of a planning entity (*kind* asset, seq or shot), or None."""
        project_path = Path(project_path)
        tokens = self._tokens.load(project_path)
        return resolve_entity_rel(project_path, tokens, kind, type_, name, seq, shot)

    def archive_folder(self, project_path: Path, rel: str) -> str:
        """Move <project>/<rel> into the project ARCHIVE; return the archived rel path."""
        return archive_folder(project_path, rel, self._user)

    def drop_tokens_under(self, project_path: Path, rel: str) -> list[str]:
        """Remove the name / seq / shot tokens whose folder is *rel* or inside it; return "section/value" keys.

        Live 2026-09-19: an archived shot kept its shot token, so anything walking the tokens (Publisher menus, a
        later Production save, shot listings) brought it back.
        """
        if not normalize_rel(rel):
            return []

        project_path = Path(project_path)
        tokens = self._tokens.load(project_path)
        doomed = token_keys_under(project_path, tokens, rel)

        removed: list[str] = []
        for section, key in doomed:
            del tokens[section][key]
            removed.append(f"{section}/{key}")

        if removed:
            self._tokens.save(project_path, tokens)
            log.info("Tokens dropped with the archive of %s: %s", normalize_rel(rel), removed)
        return removed

    def prune_absent_auto(self, project_path: Path, production: Document) -> int:
        """Drop the AUTO-origin entities whose folder no longer exists; return how many.

        Deleting a folder in the OS file manager makes its entity leave the planning, but ONLY for entities FLUX
        adopted from disk itself (origin "auto"). User-planned entities are never pruned here (a transient
        OneDrive / antivirus hiccup must not wipe someone's planning); the Publisher's ghost-token cross removes
        them. Nothing happens while the project folder itself is unreachable, so a mount hiccup never purges.
        """
        if not path_exists_safe(project_path):
            return 0

        tokens = self._tokens.load(Path(project_path))

        def folder_is_gone(kind: str, **names: str) -> bool:
            rel = resolve_entity_rel(Path(project_path), tokens, kind, **names)
            return bool(rel) and not path_exists_safe(project_path / str(rel))

        removed = 0

        kept_assets: list[Any] = []
        for asset in production.get("assets", []):
            if _is_auto(asset) and folder_is_gone("asset", type_=asset.get("type", ""), name=asset.get("name", "")):
                removed += 1
                continue
            kept_assets.append(asset)
        production["assets"] = kept_assets

        kept_sequences: list[Any] = []
        dropped_seq_ids: set[str] = set()
        for sequence in production.get("sequences", []):
            if _is_auto(sequence) and folder_is_gone("seq", seq=sequence.get("name", "")):
                removed += 1
                dropped_seq_ids.add(sequence.get("id"))
                continue
            kept_sequences.append(sequence)
        production["sequences"] = kept_sequences
        live_sequences = {sequence.get("id"): sequence for sequence in kept_sequences}

        kept_shots: list[Any] = []
        for shot in production.get("shots", []):
            # A shot whose sequence was dropped is orphaned: it goes too.
            if shot.get("seq_id") in dropped_seq_ids:
                removed += 1
                continue
            if _is_auto(shot):
                sequence = live_sequences.get(shot.get("seq_id"))
                seq_name = sequence.get("name", "") if sequence else ""
                if seq_name and folder_is_gone("shot", seq=seq_name, shot=shot.get("name", "")):
                    removed += 1
                    continue
            kept_shots.append(shot)
        production["shots"] = kept_shots

        if removed:
            plural = "y" if removed == 1 else "ies"
            log.info("Pruned %d auto entit%s absent from disk (%s)", removed, plural, Path(project_path).name)
        return removed

    def delete_seq_shot(
        self, project_path: Path, production: Document, kind: str, seq: str, shot: str = ""
    ) -> dict[str, Any]:
        """Archive the folder of a sequence / shot, drop its tokens and remove it from *production*.

        *production* is changed in place, the caller saves it. A missing folder is skipped.
        """
        main = self.resolve_entity_rel(project_path, kind, seq=seq, shot=shot)
        if main is None:
            raise ValueError(f"{kind} introuvable : {seq} {shot}".strip())

        archived: list[str] = []
        dropped: list[str] = []
        try:
            archived.append(self.archive_folder(project_path, main))
        except FileNotFoundError:
            pass
        else:
            dropped += self.drop_tokens_under(project_path, main)

        removed_ids = remove_entity(production, kind, seq, shot)
        return {"archived": archived, "tokens_dropped": dropped, "removed_ids": removed_ids}


def _is_auto(entity: Document) -> bool:
    return (entity.get("origin") or "user") == "auto"

"""Which published file a DCC loads for an entity, and the menus that pick it (ADR 0097).

An entity's publish folder is the {variant} folder of the publish template, holding vNNN/ and last/, so an import
path always matches what the publisher wrote. Scans of the menus are kept a few seconds in the given cache.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from flux_naming.constants import DEFAULT_VARIANT, LAST_LABEL, RESERVED_DIRS
from flux_naming.naming import is_version_label, project_token

from flux_importer.core.entity import Entity, entity_base, entity_key, import_menus, path_to_tokens
from flux_importer.core.import_formats import import_rank
from flux_importer.core.ports import LoadTokens, ProjectsRoot, PublishStore
from flux_importer.infrastructure.frame_sequence import sequence_from_folder
from flux_importer.infrastructure.project_files import files_in, visible_subfolders
from flux_importer.infrastructure.ttl_cache import TtlCache

PROJECTS_SECONDS = 20.0
TOKENS_SECONDS = 30.0
SCAN_SECONDS = 15.0


class ImportResolver:
    """Projects, token menus, variants, versions and the file to load, over the pipe's publish store."""

    def __init__(
        self, store: PublishStore, load_tokens: LoadTokens, projects_root: ProjectsRoot, cache: TtlCache
    ) -> None:
        self._store = store
        self._load_tokens = load_tokens
        self._projects_root = projects_root
        self._cache = cache

    def project_list(self) -> list[str]:
        """Names of the projects in the projects folder."""
        root = self._projects_root()
        return self._cache.get(
            f"projects:{root}",
            lambda: visible_subfolders(root),
            PROJECTS_SECONDS,
        )

    def import_tokens(self, project_path: Path) -> dict[str, object]:
        """Token sections the importer menus need, plus the tasks of every step."""
        return self._cache.get(
            f"tokens:{project_path}",
            lambda: import_menus(self._load_tokens(project_path)),
            TOKENS_SECONDS,
        )

    def entity_base(self, project_path: Path, entity: Entity) -> str:
        """Publish base of *entity* in *project_path*: project_..._step_task_variant (no version)."""
        return entity_base(project_token(project_path), entity)

    def publish_folder(self, project_path: Path, entity: Entity) -> Path | None:
        """The {variant} publish folder of *entity*, None when its tokens are refused."""
        try:
            name = f"{self.entity_base(project_path, entity)}_{LAST_LABEL}"
        except KeyError:
            return None
        return self._store.publish_folder(project_path, name)

    def available_variants(self, project_path: Path, entity: Entity) -> list[str]:
        """Variant folders on disk for the step and task of *entity*, the default variant first."""
        return self._cache.get(
            f"variants:{project_path}:{entity_key(entity)}",
            lambda: self._scan_variants(project_path, entity),
            SCAN_SECONDS,
        )

    def available_versions(self, project_path: Path, entity: Entity) -> list[str]:
        """Version labels of *entity*: 'last' first when present, then vNNN descending; ['last'] when none."""
        return self._cache.get(
            f"versions:{project_path}:{entity_key(entity)}",
            lambda: self._scan_versions(project_path, entity),
            SCAN_SECONDS,
        )

    def resolve(self, project_path: Path, entity: Entity, version: str = LAST_LABEL) -> dict[str, object]:
        """Find the file to load for *entity* at *version* ('last' or 'vNNN').

        Returns ok, path (absolute string or None), ext (with its dot), exists, and error when ok is False.
        A frame sequence adds is_sequence, first, last and frame_pattern.
        """
        folder = self.publish_folder(project_path, entity)
        if folder is None:
            return not_found("Cannot resolve pipeline path for given tokens")
        if not folder.is_dir():
            return not_found(f"Pipeline folder does not exist: {folder}")

        base = self.entity_base(project_path, entity)
        version = (version or LAST_LABEL).strip().lower()
        if version == LAST_LABEL:
            return self._resolve_last(folder, base)
        if not is_version_label(version):
            return not_found(f"Invalid version: {version}")
        return self._resolve_version(folder, base, version)

    def path_to_tokens(self, project_path: Path, rel_parts: Sequence[str]) -> dict[str, str]:
        """Entity tokens and version read back from a path relative to *project_path*."""
        episodes: list[str] = self._load_tokens(project_path).get("ep") or []
        return path_to_tokens(rel_parts, episodes)

    def _scan_variants(self, project_path: Path, entity: Entity) -> list[str]:
        folder = self.publish_folder(project_path, {**entity, "variant": DEFAULT_VARIANT})
        if folder is None:
            return [DEFAULT_VARIANT]

        # The variant folders are the siblings of the default one.
        found = visible_subfolders(folder.parent)
        others: list[str] = []
        for name in found:
            if name not in RESERVED_DIRS and name != DEFAULT_VARIANT:
                others.append(name)
        return [DEFAULT_VARIANT, *others]

    def _scan_versions(self, project_path: Path, entity: Entity) -> list[str]:
        folder = self.publish_folder(project_path, entity)
        if folder is None or not folder.is_dir():
            return [LAST_LABEL]

        base = self.entity_base(project_path, entity)
        labels = [LAST_LABEL] if self._store.last_extensions(folder, base) else []
        for _number, version_folder in reversed(self._store.version_dirs(folder)):
            prefix = f"{base}_{version_folder.name}"
            if any(file.name.startswith(prefix) for file in files_in(version_folder)):
                labels.append(version_folder.name)

        return labels or [LAST_LABEL]

    def _resolve_last(self, folder: Path, base: str) -> dict[str, object]:
        # last/<base>_last.<ext> (layer or copy) or the target of its .link.
        targets: list[Path] = []
        for extension in self._store.last_extensions(folder, base):
            target = self._store.last_target(folder, base, extension)
            if target is not None:
                targets.append(target)

        files = [target for target in targets if target.is_file()]
        if files:
            return self._found(files)

        for target in targets:
            if target.is_dir():
                sequence = sequence_from_folder(target, f"{base}_{target.name}")
                if sequence is not None:
                    return sequence

        # A sequence published before its .link existed: the newest version folder holds it.
        versions = self._store.version_dirs(folder)
        if versions:
            newest = versions[-1][1]
            sequence = sequence_from_folder(newest, f"{base}_{newest.name}")
            if sequence is not None:
                return sequence

        return not_found(f"No last for {base}")

    def _resolve_version(self, folder: Path, base: str, version: str) -> dict[str, object]:
        version_folder = folder / version
        stem = f"{base}_{version}"
        if version_folder.is_dir():
            files = [file for file in files_in(version_folder) if self._is_data_file_of(file, stem)]
            if files:
                return self._found(files)
            sequence = sequence_from_folder(version_folder, stem)
            if sequence is not None:
                return sequence

        return not_found(f"File not found: {version}/{stem}.*")

    def _is_data_file_of(self, file: Path, stem: str) -> bool:
        if not self._store.is_listed(file.name):
            return False
        file_stem, extension = self._store.split_published_name(file.name)
        return file_stem == stem and extension.lower() != ".json"

    def _found(self, files: list[Path]) -> dict[str, object]:
        best = min(files, key=lambda file: import_rank(self._extension(file)))
        return {"ok": True, "path": str(best), "ext": self._extension(best), "exists": True}

    def _extension(self, file: Path) -> str:
        """Data extension, compound ones included; a LAST .link reports its target's."""
        return self._store.split_published_name(file.name)[1].lower()


def not_found(error: str) -> dict[str, object]:
    """Resolve answer when no file loads."""
    return {"ok": False, "path": None, "ext": "", "exists": False, "error": error}

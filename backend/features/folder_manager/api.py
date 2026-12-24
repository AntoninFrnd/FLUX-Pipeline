"""Public door of folder_manager: the only module other code imports from features.folder_manager.

The engine is the flux_folders brick (bricks/flux_folders). This door plugs in what only FLUX knows: tokens.json
(core.tokens_store), the setup folder (core.project_setup), the repository
(locks, logical-key migration), the projects root (core.paths), the Painter presets of dcc.api and
backend/resources/scenes/houdini.
Services are built at each call and read core.* through its modules, so tests that patch core.* or this door are
followed.
"""

from __future__ import annotations

from pathlib import Path

from core import constants, paths, project_setup, repository_factory, tokens_store
from flux_folders import (
    PROJECT_SCHEMA,
    Assets,
    JsonObject,
    Locks,
    ProjectConfigs,
    Projects,
    Sequences,
    TaskFolder,
    TaskFolderRequest,
    TaskFolders,
    ensure_artist_folders,
    is_direct_project_dir,
    preset_library,
    validate_project_config,
)
from flux_folders import relative_path as tokens_relative_path
from flux_naming.tokens import TokensDocument
from flux_work import SOFTWARE_EXTS

__all__ = [
    "PROJECT_SCHEMA",
    "TaskFolder",
    "TaskFolderRequest",
    "create_asset",
    "create_project",
    "create_sequence",
    "create_shot",
    "create_task_folder",
    "ensure_artist_folders",
    "ensure_project_config",
    "find_task_folder",
    "heal_tokens_from_disk",
    "is_direct_project_dir",
    "is_locked",
    "list_assets",
    "list_projects",
    "list_shots",
    "load_locks",
    "preset_library",
    "project_config_path",
    "project_exists",
    "read_project_config",
    "read_work_profiles",
    "relative_path",
    "seq_label_for",
    "set_lock",
    "set_painter_presets",
    "shot_label_for",
    "update_sequence",
    "validate_project_config",
    "with_setup",
    "write_project_settings",
    "write_work_profiles",
]

HOUDINI_RESOURCES = Path(__file__).resolve().parents[2] / "resources" / "scenes" / "houdini"


# ── project.json ──────────────────────────────────────────────────────────────


def project_config_path(project_path: Path) -> Path:
    """Where project.json of *project_path* lives (in the project's setup folder)."""
    return _configs().path(project_path)


def read_project_config(project_path: Path) -> JsonObject | None:
    """project.json content, None when absent or unreadable."""
    return _configs().read(project_path)


def ensure_project_config(project_path: Path) -> tuple[JsonObject, list[str]]:
    """Create or heal project.json; (config, warnings)."""
    return _configs().ensure(project_path)


def write_project_settings(project_path: Path, settings: object) -> JsonObject:
    """Merge *settings* into project.json; ValueError when invalid, OSError when not written."""
    return _configs().write_settings(project_path, settings)


def read_work_profiles(project_path: Path) -> list[JsonObject]:
    """Work profiles shared by the project."""
    return _configs().work_profiles(project_path)


def write_work_profiles(project_path: Path, profiles: object) -> list[JsonObject]:
    """Replace the project's shared work profiles."""
    return _configs().write_work_profiles(project_path, profiles)


def set_painter_presets(project_path: Path, names: list[str]) -> None:
    """Record the Painter export presets the project uses."""
    _configs().set_painter_presets(project_path, names)


# ── projects and assets ───────────────────────────────────────────────────────


def create_project(
    project_name: str, projects_root: Path | None = None, *, painter_presets: list[str] | None = None
) -> Path:
    """Create a project under *projects_root* (DOSSIER_PROJETS by default); FileExistsError / ValueError."""
    return _projects(projects_root).create(project_name, painter_presets)


def project_exists(project_name: str, projects_root: Path | None = None) -> bool:
    """True if a project with *project_name* (raw or formatted) already exists."""
    return _projects(projects_root).exists(project_name)


def list_projects(projects_root: Path | None = None) -> list[str]:
    """Sorted project names under *projects_root* (DOSSIER_PROJETS by default)."""
    return _projects(projects_root).names()


def create_asset(project_path: Path, type_: str, asset_name: str) -> Path:
    """Create assets/{type}/{name}/ and register the name token."""
    return Assets(_TokenStore()).create(project_path, type_, asset_name)


def heal_tokens_from_disk(project_path: Path) -> int:
    """Register on-disk assets / sequences / shots that have no token yet; how many were added."""
    return Assets(_TokenStore()).heal_from_disk(project_path)


def list_assets(project_path: Path, type_: str | None = None) -> list[str]:
    """Sorted asset names, of one type when *type_* is given."""
    return Assets(_TokenStore()).names(project_path, type_)


def relative_path(project_path: Path, project: str, rel_path: str) -> str:
    """Houdini path of *rel_path* with $PROD/$SEQ/$SHOT/$ASSET (Copy Path Relative)."""
    return tokens_relative_path(tokens_store.load_tokens(project_path) or {}, project, rel_path)


# ── sequences and shots ───────────────────────────────────────────────────────


def seq_label_for(project_path: Path, number: int) -> str:
    """Existing seq token with this number (any width), else a new padded label."""
    return _sequences().seq_label_for(project_path, number)


def shot_label_for(project_path: Path, seq_label: str, number: int) -> str:
    """Existing shot of *seq_label* with this number (any width), else a new padded label."""
    return _sequences().shot_label_for(project_path, seq_label, number)


def create_sequence(
    project_path: Path, seq_number: int, *, ep: int | str | None = None, seq_label: str | None = None
) -> Path:
    """Create shots/[{ep}/]{seq}/; FileExistsError when there."""
    return _sequences().create_sequence(project_path, seq_number, ep=ep, seq_label=seq_label)


def create_shot(
    project_path: Path,
    seq_number: int,
    shot_number: int,
    *,
    ep: int | str | None = None,
    seq_label: str | None = None,
    shot_label: str | None = None,
) -> Path:
    """Create a shot folder; FileExistsError when there."""
    return _sequences().create_shot(
        project_path, seq_number, shot_number, ep=ep, seq_label=seq_label, shot_label=shot_label
    )


def update_sequence(
    project_path: Path,
    seq_number: int,
    shots: list[JsonObject] | None = None,
    *,
    ep: int | str | None = None,
    seq_label: str | None = None,
    counts: dict[str, int] | None = None,
) -> Path:
    """Idempotent sequence + shots for Production."""
    return _sequences().update_sequence(project_path, seq_number, shots, ep=ep, seq_label=seq_label, counts=counts)


def list_shots(project_path: Path, seq_number: int | None = None) -> list[str]:
    """Sorted "seq/shot" keys, optionally of a single sequence."""
    return _sequences().shots(project_path, seq_number)


# ── task folders made by hand ─────────────────────────────────────────────────


def find_task_folder(project_path: Path, request: TaskFolderRequest) -> TaskFolder:
    """Where a folder made by hand would go; ValueError with the reason when a name is refused."""
    return TaskFolders(_TokenStore(), SOFTWARE_EXTS).find(project_path, request)


def create_task_folder(project_path: Path, request: TaskFolderRequest) -> TaskFolder:
    """Create a task folder by hand; ValueError, or FileExistsError when it is there."""
    return TaskFolders(_TokenStore(), SOFTWARE_EXTS).create(project_path, request)


# ── locks ─────────────────────────────────────────────────────────────────────


def load_locks(project_path: Path) -> list[str]:
    """Sorted locked relative paths of a project."""
    return _locks().load(project_path)


def with_setup(locked: list[str]) -> list[str]:
    """*locked* plus the setup folder, always locked."""
    return _locks().with_setup(locked)


def is_locked(project_path: Path, rel_path: str) -> bool:
    """True if *rel_path* is locked."""
    return _locks().is_locked(project_path, rel_path)


def set_lock(project_path: Path, rel_path: str, locked: bool) -> list[str]:
    """Add or remove the lock of *rel_path*; the updated list."""
    return _locks().set(project_path, rel_path, locked)


# ── wiring, built at each call ────────────────────────────────────────────────


def _configs() -> ProjectConfigs:
    return ProjectConfigs(_SetupFolder(), repository_factory.on_project_identity_created)


def _projects(projects_root: Path | None) -> Projects:
    root = projects_root or paths.get_projects_dir()
    return Projects(root, _TokenStore(), _configs(), HOUDINI_RESOURCES, _bundled_painter_presets)


def _sequences() -> Sequences:
    return Sequences(_TokenStore())


def _locks() -> Locks:
    return Locks(_Repository(), _SetupFolder())


def _bundled_painter_presets() -> list[str]:
    from dcc import api as dcc_api  # noqa: PLC0415  the DCC drivers load on use

    return dcc_api.painter_bundled_presets()


class _TokenStore:
    """The TokenStore port over core.tokens_store, read through its module so patches on it are followed."""

    def load(self, project_path: Path) -> TokensDocument:
        return tokens_store.load_tokens(project_path)

    def save(self, project_path: Path, tokens: TokensDocument) -> bool:
        return tokens_store.save_tokens(project_path, tokens)

    def add(self, project_path: Path, section: str, value: str, attach: object = None) -> bool:
        return tokens_store.add_token(project_path, section, value, attach)

    def shot_keys(self, project_path: Path) -> list[tuple[str, str]]:
        return tokens_store.shot_keys(project_path)


class _SetupFolder:
    @property
    def folder_name(self) -> str:
        return constants.SETUP_DIR

    def config_path(self, project_path: Path) -> Path:
        return project_setup.setup_path(project_path, constants.JSON_PROJECT)

    def is_setup_rel(self, rel_path: str) -> bool:
        return project_setup.is_setup_rel(rel_path)


class _Repository:
    # The repository is legacy code typed with bare dict / list, which pyright strict reports as unknown.
    def get(self, collection: str, key: str) -> object:
        return repository_factory.get_repository().get(collection, key)  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]

    def set(self, collection: str, key: str, value: JsonObject) -> bool:
        return repository_factory.get_repository().set(collection, key, value)  # pyright: ignore[reportUnknownMemberType]

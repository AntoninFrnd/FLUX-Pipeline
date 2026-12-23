"""Create a new project on disk: name check, standard folder tree, tokens.json (ADR 0097), project.json (ADR 0006),
the Houdini lighting templates of template/ and the Painter presets the project starts with."""

from __future__ import annotations

import shutil
from pathlib import Path

from flux_naming.constants import ARTISTS_DIR, ASSETS_DIR, SHOTS_DIR
from flux_naming.naming import format_token, validate_token
from flux_naming.tokens import build_default_tokens
from flux_runtime.logs import get_logger

from flux_folders.core.ports import BundledPainterPresets, TokenStore
from flux_folders.services.project_config import ProjectConfigs

log = get_logger(__name__)

# template/ holds the interchangeable Houdini lighting base scenes the seq / shot generators read.
TEMPLATE_SUBDIR = "template"
# The pipeline seed copied into template/: the shot scene refines the seq lighting but starts from the same rig.
SEED_NAME = "flux_template_sequence.hip"
SEEDED_NAMES = ("flux_template_sequence.hip", "flux_template_shot.hip")


def project_dirs() -> tuple[str, ...]:
    """Folders created inside every new project: assets/{type} per default type, shots/, template/."""
    types = [str(type_) for type_ in build_default_tokens()["type"]]
    return (*(f"{ASSETS_DIR}/{type_}" for type_ in types), SHOTS_DIR, TEMPLATE_SUBDIR)


def ensure_artist_folders(project_path: Path, artists: list[str]) -> None:
    """Give each artist their free space, user/<ARTIST>. Nothing is ever written in it or removed from it."""
    for artist in artists:
        try:
            (project_path / ARTISTS_DIR / artist).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.warning("No folder for %s in %s: %s", artist, project_path.name, exc)


def project_names(projects_root: Path) -> list[str]:
    """Sorted names of the projects found under *projects_root*."""
    try:
        names: list[str] = []
        for path in projects_root.iterdir():
            if path.is_dir() and not path.name.startswith("."):
                names.append(path.name)
        return sorted(names)
    except OSError:
        return []


class Projects:
    """The projects of one projects root."""

    def __init__(
        self,
        projects_root: Path,
        tokens: TokenStore,
        configs: ProjectConfigs,
        houdini_seeds: Path,
        bundled_painter_presets: BundledPainterPresets,
    ) -> None:
        self._root = projects_root
        self._tokens = tokens
        self._configs = configs
        self._houdini_seeds = houdini_seeds
        self._bundled_painter_presets = bundled_painter_presets

    def create(self, project_name: str, painter_presets: list[str] | None = None) -> Path:
        """Create a project; *project_name* is formatted (format_token: lowercase, no accents).

        Returns the project root. FileExistsError when it already exists, ValueError when the name is invalid.
        """
        safe_name = format_token(project_name)
        error = validate_token(safe_name)
        if error:
            raise ValueError(f"Invalid project name {project_name!r}: {error}")
        project_path = self._root / safe_name
        if project_path.exists():
            raise FileExistsError(f"Project '{safe_name}' already exists at {project_path}")

        for rel in project_dirs():
            (project_path / rel).mkdir(parents=True, exist_ok=True)
        self._seed_templates(project_path)
        if not self._tokens.save(project_path, build_default_tokens()):
            log.error("Could not write tokens.json for new project at %s", project_path)
        self._configs.ensure(project_path)
        # FLUX_BEAUTY_MAPS is ticked by default; the artist changes the project's presets in the Shelf Manager.
        self._configs.set_painter_presets(project_path, painter_presets or self.default_painter_presets())

        log.info("Project created: %s", project_path)
        return project_path

    def exists(self, project_name: str) -> bool:
        """True if a project with *project_name* (raw or formatted) already exists."""
        return (self._root / format_token(project_name)).exists()

    def names(self) -> list[str]:
        """Sorted names of the projects found under the root."""
        return project_names(self._root)

    def default_painter_presets(self) -> list[str]:
        """Painter presets a new project starts with: the shipped BEAUTY preset."""
        try:
            bundled = self._bundled_painter_presets()
        except Exception:  # noqa: BLE001  no preset shipped: none ticked
            return []
        beauty = next((name for name in bundled if "BEAUTY" in name.upper()), None)
        return [beauty] if beauty else []

    def _seed_templates(self, project_path: Path) -> None:
        """Seed <project>/template/ with the default Houdini lighting base scenes.

        Idempotent: never overwrites files the team may have customised. A missing seed only logs. The seed must stay
        a .hip: opening a .hipnc makes the whole Houdini session save non-commercial files.
        """
        seed = self._houdini_seeds / SEED_NAME
        if not seed.is_file():
            log.warning("Houdini template seed missing (%s); template/ left empty.", seed)
            return
        for name in SEEDED_NAMES:
            destination = project_path / TEMPLATE_SUBDIR / name
            if destination.exists():
                continue
            try:
                shutil.copy2(seed, destination)
                log.info("Seeded Houdini template: %s", destination)
            except OSError as exc:
                log.warning("Could not seed Houdini template %s: %s", destination, exc)

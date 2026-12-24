"""The FLUX side of the Flows ports: core.* and the feature doors behind flux_flows.core.ports (ADR 0100 point 1).

node_packs.plug_node_packs calls plug_flow_ports first, so every process that runs flows has both; importing this
module does nothing. Each method looks its FLUX function up at call time, so a root changed in the settings and the
tests' patches of core.* or of the doors are followed.
"""

from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from pathlib import Path
from typing import Any

# Imported first for its effect: it puts the src folder of each brick on sys.path in dev (core/__init__.py).
import core  # noqa: F401  # pyright: ignore[reportUnusedImport]
from flux_flows.core.ports import Audience, FlowJob, FlowPorts, JobRefusedError, ProjectSetupError, use_ports


def plug_flow_ports() -> None:
    """Give Flows the FLUX side of each of its ports."""
    use_ports(
        FlowPorts(
            folders=FluxFolders(),
            settings=FluxSettings(),
            artists=FluxArtists(),
            mentions=FluxMentions(),
            programs=FluxPrograms(),
            archive=FluxArchive(),
            jobs=FluxJobs(),
            roles=FluxRoles(),
            chat=FluxTeamChat(),
            guard=guard_api,
        )
    )


def guard_api(app: Any) -> Any:  # noqa: ANN401 - any ASGI app
    """*app* behind the API token of the FLUX backend, the rule main.py applies."""
    from core.api_auth import ApiAuthMiddleware  # noqa: PLC0415 - read at call time (see module docstring)

    return ApiAuthMiddleware(app)


class FluxFolders:
    """The folders under FLUX_ROOT, through core.paths."""

    def root(self) -> Path | None:
        """FLUX_ROOT, None before the first-launch setup."""
        from core import paths  # noqa: PLC0415 - read at call time (see module docstring)

        return paths.get_flux_root()

    def projects_dir(self) -> Path:
        """<FLUX_ROOT>/DOSSIER_PROJETS."""
        from core import paths  # noqa: PLC0415

        return paths.get_projects_dir()

    def project_dir(self, project: str) -> Path:
        """<FLUX_ROOT>/DOSSIER_PROJETS/<project>."""
        from core import paths  # noqa: PLC0415

        return paths.get_project_path(project)

    def project_setup_dir(self, project: str) -> Path:
        """The _flux_setup folder of the project."""
        from core import constants  # noqa: PLC0415

        return self.project_dir(project) / constants.SETUP_DIR

    def config_dir(self) -> Path:
        """<FLUX_ROOT>/config."""
        from core import paths  # noqa: PLC0415

        return paths.get_config_dir()

    def user_dir(self, user: str) -> Path:
        """<FLUX_ROOT>/user_spec/<user>."""
        from core import paths  # noqa: PLC0415

        return paths.get_user_dir(user)

    def expand_root(self, text: str) -> Path:
        """A "$FLUX/..." path as a path of this machine."""
        from core import paths  # noqa: PLC0415

        return paths.from_flux_token(text)

    def portable_path(self, path: Path | str) -> str:
        """The "$FLUX/..." form of a path under FLUX_ROOT."""
        from core import paths  # noqa: PLC0415

        return paths.to_flux_token(path)


class FluxSettings:
    """project.json through the folder manager door, the DCC ports of core.constants, the bricks of pipe.yaml."""

    def project_config(self, project: str) -> Mapping[str, object] | None:
        """project.json of the project, None when absent or unreadable."""
        from core import paths  # noqa: PLC0415
        from features.folder_manager import api as folder_door  # noqa: PLC0415

        return folder_door.read_project_config(paths.get_project_path(project))

    def dcc_port_ranges(self) -> Mapping[str, tuple[int, int]]:
        """The port table shared with the DCC bridges, environment overrides included."""
        from core import constants  # noqa: PLC0415

        return constants.DCC_PORT_RANGES

    def inactive_bricks(self, project: str) -> AbstractSet[str]:
        """The bricks its pipe.yaml leaves out; none without the file, or before the first setup."""
        from brick_table import BRICK_NAMES  # noqa: PLC0415
        from core import paths  # noqa: PLC0415
        from providers.manifest import ManifestError, load_manifest, manifest_path  # noqa: PLC0415

        pipe_file = manifest_path(project) if paths.get_flux_root() else None
        if pipe_file is None:
            return frozenset()
        try:
            manifest = load_manifest(pipe_file)
        except ManifestError as exc:
            raise ProjectSetupError(str(exc)) from exc
        return set(BRICK_NAMES) - set(manifest.bricks)


class FluxArtists:
    """The active user, the User.json blobs and the rename table of accounts."""

    def current_user(self) -> str | None:
        """The FLUX user of this workstation."""
        from core import config  # noqa: PLC0415

        return config.get_current_user()

    def user_settings(self, user: str) -> Mapping[str, object]:
        """User.json of the artist, {} when absent or unreadable."""
        from utils import user_utils  # noqa: PLC0415

        return user_utils.read_user_data(user)

    def renamed(self) -> Mapping[str, str]:
        """The rename table through the accounts door."""
        from features.accounts import api as accounts_door  # noqa: PLC0415

        return accounts_door.load_aliases()


class FluxMentions:
    """@name in a board comment, as in the team chat: real artists, old names followed, never oneself."""

    def notify(self, text: str, author: str, project: str, page: str) -> bool:
        """Send the phone notification of the notify door to the artists named."""
        from features.activity import api as activity_door  # noqa: PLC0415
        from features.notify import api as notify_door  # noqa: PLC0415

        targets = activity_door.mentioned_artists(text, author)
        if not targets:
            return False

        notify_door.on_mentions(author, targets, project, "mention", page, "board", text)
        return True


class FluxPrograms:
    """The launcher door: exe paths of the user settings, startup scripts, FLUX's Python kept out of the children."""

    def launch_dcc(self, launcher_key: str, scene: str | None) -> bool:
        """Start a DCC with its FLUX startup scripts."""
        from features.launcher import api as launcher_door  # noqa: PLC0415

        return launcher_door.launch_dcc(launcher_key, scene)

    def launch_exe(self, exe: str, scene: str | None, label: str) -> bool:
        """Start the program of an extension bridge."""
        from features.launcher import api as launcher_door  # noqa: PLC0415

        return launcher_door.launch_exe(exe, scene, label=label)

    def dcc_exe(self, launcher_key: str) -> str | None:
        """The exe in the version of the active project, else the settings' one, else the best detected."""
        from features.launcher import api as launcher_door  # noqa: PLC0415

        return launcher_door.resolve_exe(launcher_key)

    def program_next_to(self, launcher_key: str, program: str) -> Path | None:
        """*program* next to a DCC in the version of the active project, else next to the exe of the settings."""
        from features.launcher import api as launcher_door  # noqa: PLC0415

        return launcher_door.find_next_to(launcher_key, program)

    def clean_environment(self) -> dict[str, str]:
        """The environment without FLUX's Python."""
        from features.launcher import api as launcher_door  # noqa: PLC0415

        return launcher_door.clean_environment()


class FluxArchive:
    """<project>/ARCHIVE/<date>_<ARTIST>/ through the production door."""

    def destination(self, project_path: Path, relative: str, user: str | None) -> Path | None:
        """Where the file would land today."""
        from features.production import api as production_door  # noqa: PLC0415

        return production_door.archive_destination(project_path, relative, user)

    def archive(self, project_path: Path, relative: str, user: str | None) -> str:
        """Move the file into the project ARCHIVE."""
        from features.production import api as production_door  # noqa: PLC0415

        return production_door.archive_folder(project_path, relative, user)


class FluxJobs:
    """The dispatcher door: this workstation or Tractor, as the project settings say."""

    def send(self, job: FlowJob) -> Mapping[str, Any]:
        """Submit the job; the refusals of the dispatcher keep their text."""
        from features.dispatcher import api as dispatcher_door  # noqa: PLC0415

        dispatched = dispatcher_door.DispatchJob(
            title=job.title,
            user=job.user,
            project=job.project,
            tasks=job.tasks,
            priority=job.priority,
            metadata=job.metadata,
        )
        try:
            return dispatcher_door.submit(dispatched, job.project_path)
        except dispatcher_door.DispatchError as exc:
            raise JobRefusedError(str(exc)) from exc


class FluxRoles:
    """The roles door, for the projects that exist."""

    def role_of(self, project: str, user: str) -> str | None:
        """The role of the artist, None on an unknown project."""
        from features.roles import api as roles_door  # noqa: PLC0415
        from utils import project_utils  # noqa: PLC0415

        if not project_utils.project_exists(project):
            return None
        return roles_door.role_of(project, user)


class FluxTeamChat:
    """The Team chat: messages through the activity door, channels through the team door."""

    def post_message(
        self,
        user: str,
        message: str,
        project: str,
        *,
        channel: str | None = None,
        reply_to: str | None = None,
        via: str | None = None,
        audience: Audience | None = None,
    ) -> str | None:
        """A message in the project chat through the activity door; its id, None on failure."""
        from features.activity import api as activity_door  # noqa: PLC0415

        return activity_door.post_message(
            user, message, project, channel=channel, reply_to=reply_to, via=via, audience=audience
        )

    def channel_audience(self, project: str, channel: str) -> Audience | None:
        """In a restricted channel, only those who see it are mentioned; None for general."""
        if channel == "general":
            return None
        from features.team import api as team_door  # noqa: PLC0415

        def sees_channel(user: str) -> bool:
            return channel not in team_door.hidden_channels(project, user)

        return sees_channel

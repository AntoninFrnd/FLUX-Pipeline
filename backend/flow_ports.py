"""The FLUX side of the Flows ports: core.* and the feature doors behind flux_flows.ports (ADR 0100 point 1).

node_packs.plug_node_packs calls plug_flow_ports first, so every process that runs flows has both; importing this
module does nothing. Each method looks its FLUX function up at call time, so a root changed in the settings and the
tests' patches of core.* or of the doors are followed.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flux_flows.ports import FlowJob, FlowPorts, JobRefusedError, use_ports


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
        )
    )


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
        """<FLUX_ROOT>/CONFIG."""
        from core import paths  # noqa: PLC0415

        return paths.get_config_dir()

    def user_dir(self, user: str) -> Path:
        """<FLUX_ROOT>/USER/<user>."""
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
    """project.json through the folder manager door, and the DCC ports of core.constants."""

    def project_config(self, project: str) -> Mapping[str, object] | None:
        """project.json of the project, None when absent or unreadable."""
        from core import paths  # noqa: PLC0415
        from features.folder_manager import api as folder_door  # noqa: PLC0415

        return folder_door.read_project_config(paths.get_project_path(project))

    def dcc_port_ranges(self) -> Mapping[str, tuple[int, int]]:
        """The port table shared with the DCC bridges, environment overrides included."""
        from core import constants  # noqa: PLC0415

        return constants.DCC_PORT_RANGES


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
        from features.notify import api as notify_door  # noqa: PLC0415

        targets = mentioned_artists(text, author)
        if not targets:
            return False

        notify_door.on_mentions(author, targets, project, "mention", page, "board", text)
        return True


def mentioned_artists(text: str, author: str) -> list[str]:
    """The current names of the artists written as @name in *text*, *author* left out."""
    from features.accounts import api as accounts_door  # noqa: PLC0415
    from features.activity import api as activity_door  # noqa: PLC0415

    pings = activity_door.parse_pings(text)
    if not pings:
        return []

    known = {user.lower(): user for user in activity_door.get_user_list()}
    renamed = accounts_door.load_aliases()
    for old, current in renamed.items():
        artist = known.get(current.lower())
        if artist:
            known.setdefault(old.lower(), artist)

    targets: list[str] = []
    for ping in pings:
        artist = known.get(ping.lower())
        if not artist or artist in targets:
            continue
        if not accounts_door.same_user(artist, author, renamed):
            targets.append(artist)
    return targets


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
        """The exe chosen in the settings, else the best one detected."""
        from features.launcher import api as launcher_door  # noqa: PLC0415

        return launcher_door.resolve_exe(launcher_key)

    def program_next_to(self, launcher_key: str, program: str) -> Path | None:
        """*program* next to the exe of a DCC, chosen exe first."""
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

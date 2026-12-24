"""What Flows asks of the pipe it runs in: folders, artists, programs, jobs, roles, chat (ADR 0100 point 1).

The engine knows no FLUX module: it calls these contracts, and its host plugs one implementation of each at
startup with ``use_ports`` (the FLUX backend: ``backend/flow_ports.py``). Several calls raise RuntimeError while
the pipe has no root folder yet; the engine reads that as "this scope is not available".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

# Who may be told about a message: True for the artists who see its channel.
Audience = Callable[[str], bool]

# Wraps an ASGI app so that only the callers of the pipe reach it, WebSockets included.
ApiGuard = Callable[[Any], Any]


class PortsNotPluggedError(Exception):
    """Flows was used before its host called ``use_ports``.

    Not a RuntimeError on purpose: the engine catches RuntimeError as "no root folder yet", which would hide a
    forgotten registration behind empty flow lists.
    """


class ProjectSetupError(Exception):
    """The setup file of a project cannot be used. The message, shown to the user, says why."""


class PipeFolders(Protocol):
    """Where the pipe keeps its files. Without a root folder, every folder method but ``root`` raises RuntimeError."""

    def root(self) -> Path | None:
        """The root folder of the pipe, None before the first setup."""
        ...

    def projects_dir(self) -> Path:
        """The folder that holds one folder per project."""
        ...

    def project_dir(self, project: str) -> Path:
        """The folder of *project*, existing or not."""
        ...

    def project_setup_dir(self, project: str) -> Path:
        """The folder of *project* that holds the pipe's own files, away from the artists' work."""
        ...

    def config_dir(self) -> Path:
        """The configuration folder shared by the team."""
        ...

    def user_dir(self, user: str) -> Path:
        """The personal folder of *user*."""
        ...

    def expand_root(self, text: str) -> Path:
        """*text* with a leading root token replaced by this machine's root; other paths are unchanged."""
        ...

    def portable_path(self, path: Path | str) -> str:
        """*path* with this machine's root replaced by the root token; a path outside the root is unchanged."""
        ...


class PipeSettings(Protocol):
    """The settings of the pipe the engine reads."""

    def project_config(self, project: str) -> Mapping[str, object] | None:
        """The advanced settings of *project*, None when absent or unreadable."""
        ...

    def dcc_port_ranges(self) -> Mapping[str, tuple[int, int]]:
        """{soft key: (first TCP port, number of ports)} reserved for the DCC bridges."""
        ...

    def inactive_bricks(self, project: str) -> AbstractSet[str]:
        """The bricks *project* does not use, by the names given to ``registry.use_packs``; ProjectSetupError."""
        ...


class Artists(Protocol):
    """The people of the pipe, and the one working on this machine."""

    def current_user(self) -> str | None:
        """The artist of this machine, None before the first setup."""
        ...

    def user_settings(self, user: str) -> Mapping[str, object]:
        """The saved settings of *user*, empty when there are none."""
        ...

    def renamed(self) -> Mapping[str, str]:
        """{OLD NAME: CURRENT NAME} of the renamed artists, in upper case."""
        ...


class Mentions(Protocol):
    """The @name of a text, told to the artists named."""

    def notify(self, text: str, author: str, project: str, page: str) -> bool:
        """Notify the artists *author* named in a comment of *page*; False when it names nobody else."""
        ...


class ProgramLauncher(Protocol):
    """The DCCs installed on this machine. *launcher_key* names one: maya, houdini, substance_painter..."""

    def launch_dcc(self, launcher_key: str, scene: str | None) -> bool:
        """Start a DCC detached, on *scene* or empty; True once started."""
        ...

    def launch_exe(self, exe: str, scene: str | None, label: str) -> bool:
        """Start any program detached like a DCC, *label* naming it in the log; True once started."""
        ...

    def dcc_exe(self, launcher_key: str) -> str | None:
        """The executable of a DCC, None when it is not installed."""
        ...

    def program_next_to(self, launcher_key: str, program: str) -> Path | None:
        """*program* (hython.exe, mayapy.exe) installed next to the executable of a DCC."""
        ...

    def clean_environment(self) -> dict[str, str]:
        """The environment for a child process, without the Python of the host."""
        ...


class ProjectArchive(Protocol):
    """Files put aside in the project instead of being erased. *relative* is relative to the project folder."""

    def destination(self, project_path: Path, relative: str, user: str | None) -> Path | None:
        """Where ``archive`` would move the file, None when it would refuse. Moves nothing."""
        ...

    def archive(self, project_path: Path, relative: str, user: str | None) -> str:
        """Move the file or folder; its new relative path. ValueError when refused, OSError when the move fails."""
        ...


@dataclass(frozen=True)
class FlowJob:
    """The tasks collected by a dispatch loop, to send as one job."""

    title: str
    user: str
    project: str
    project_path: Path | None
    tasks: list[Any]  # made by the host's own submit node, given back as they are
    priority: int
    metadata: dict[str, str]


class JobRefusedError(Exception):
    """The host did not take a job. The message says what to do."""


class JobSender(Protocol):
    """Where the jobs of a flow run: this machine, a render farm..."""

    def send(self, job: FlowJob) -> Mapping[str, Any]:
        """Send *job*; the answer holds "job_id" and "backend". JobRefusedError when it is not taken."""
        ...


class ProjectRoles(Protocol):
    """The job of each artist on a project."""

    def role_of(self, project: str, user: str) -> str | None:
        """The role of *user* on *project*; None without one, or when the project does not exist."""
        ...


class TeamChat(Protocol):
    """The chat of a project, one thread per channel."""

    def channel_audience(self, project: str, channel: str) -> Audience | None:
        """Who sees *channel*; None when everyone does."""
        ...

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
        """Post a message as *user*, on behalf of *via*; its id, None on failure."""
        ...


@dataclass(frozen=True)
class FlowPorts:
    """One implementation of each contract, plugged together."""

    folders: PipeFolders
    settings: PipeSettings
    artists: Artists
    mentions: Mentions
    programs: ProgramLauncher
    archive: ProjectArchive
    jobs: JobSender
    roles: ProjectRoles
    chat: TeamChat
    # Needed by serve.py alone, which refuses to start without one: these routes run code.
    guard: ApiGuard | None = None


_plugged: FlowPorts | None = None


def use_ports(ports: FlowPorts) -> None:
    """Plug the host; the last call wins."""
    global _plugged
    _plugged = ports


def plugged_ports() -> FlowPorts:
    """The ports of the host; PortsNotPluggedError when it plugged none."""
    if _plugged is None:
        raise PortsNotPluggedError("Flows has no host: call flux_flows.core.ports.use_ports before using it")
    return _plugged

"""What Flows asks of the pipe it runs in: folders, settings, artists and mentions (ADR 0100 point 1).

The engine knows no FLUX module: it calls these contracts, and its host plugs one implementation of each at
startup with ``use_ports`` (the FLUX backend: ``backend/flow_ports.py``). Several calls raise RuntimeError while
the pipe has no root folder yet; the engine reads that as "this scope is not available".
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class PortsNotPluggedError(Exception):
    """Flows was used before its host called ``use_ports``.

    Not a RuntimeError on purpose: the engine catches RuntimeError as "no root folder yet", which would hide a
    forgotten registration behind empty flow lists.
    """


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


@dataclass(frozen=True)
class FlowPorts:
    """One implementation of each contract, plugged together."""

    folders: PipeFolders
    settings: PipeSettings
    artists: Artists
    mentions: Mentions


_plugged: FlowPorts | None = None


def use_ports(ports: FlowPorts) -> None:
    """Plug the host; the last call wins."""
    global _plugged
    _plugged = ports


def plugged_ports() -> FlowPorts:
    """The ports of the host; PortsNotPluggedError when it plugged none."""
    if _plugged is None:
        raise PortsNotPluggedError("Flows has no host: call flux_flows.ports.use_ports before using it")
    return _plugged

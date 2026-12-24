"""Public door of team: the only module other code imports from features.team.

The engine is the flux_team brick (bricks/flux_team): the channels, groups, reactions and pins of a project's team
chat, its attachments and the channels each artist muted. This door plugs into it what only the FLUX backend knows:
the project's team and attachment folders and the users folder (core.paths), the per author journals of the TOOL
pages (flux_flows.services.page_data, which checks the fields, keeps an etag and compacts), the TOOL page access rule
(flux_flows.core.pages: people, roles, renamed artists) and the project roles (features.roles).

The services are built at each call, so a test that patches core.paths, this door's folders or the roles door is
followed. A TeamError of the brick leaves this door as a FlowStoreError with the same status, the error the routers
already answer.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import Any

from core import paths
from core.project_setup import setup_path
from flux_flows.core.pages import Access, DataSpec, page_for
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.services import page_data
from flux_team import (
    FIELDS,
    GENERAL,
    MAX_MUTED,
    Operation,
    Record,
    Standing,
    TeamChannels,
    TeamError,
    attach,
    attached_file,
    channel_record,
    is_read_only,
    read_mutes,
    write_mutes,
)
from flux_team import is_muted as muted_in

from features.roles import api as roles_api

__all__ = [
    "GENERAL",
    "MAX_MUTED",
    "attach_file",
    "attached_file_path",
    "channel_record",
    "files_dir",
    "hidden_channels",
    "is_muted",
    "is_read_only",
    "read_mutes_of",
    "read_team",
    "team_folder",
    "write_mutes_of",
    "write_team",
]

_TEAM_FOLDER_NAME = "team"
_FILES_FOLDER_NAME = "team_files"
# The project roles action that lets a person manage the channels (and see every one).
_MANAGE_CHANNELS = "team_channels"


def team_folder(project: str) -> Path:
    """The team journal folder of *project*; raises RuntimeError while FLUX has no root."""
    return setup_path(paths.get_project_path(project), _TEAM_FOLDER_NAME)


def files_dir(project: str) -> Path:
    """The attachment folder of *project*; raises RuntimeError while FLUX has no root."""
    return setup_path(paths.get_project_path(project), _FILES_FOLDER_NAME)


def read_team(project: str, known_etag: str | None = None) -> dict[str, Any]:
    """{etag, unchanged, records} of the team journal; only {etag, unchanged: True} when *known_etag* is current."""
    return _channels().read(project, known_etag)


def write_team(project: str, operations: list[Operation], *, user: str, is_lead: bool) -> dict[str, Any]:
    """Append *operations* to *user*'s team journal: {rids, etag}. Channels, groups and pins: leads only."""
    with _as_store_error():
        return _channels().write(project, operations, user, is_lead)


def hidden_channels(project: str, user: str, records: list[Record] | None = None) -> set[str]:
    """Channels *user* does not see on *project* (none for a lead or a supervisor)."""
    return _channels().hidden_channels(project, user, records)


def attach_file(project: str, source: str) -> dict[str, object]:
    """Copy the local file *source* into the attachment folder: {name, file, size, image}."""
    with _as_store_error():
        return attach(files_dir(project), source)


def attached_file_path(project: str, name: str) -> Path:
    """The stored attachment *name* of *project* (FlowStoreError 400 / 404 otherwise)."""
    with _as_store_error():
        return attached_file(files_dir(project), name)


def read_mutes_of(user: str, project: str) -> dict[str, list[str]]:
    """{channels, groups} *user* muted on *project*; nothing muted while FLUX has no root."""
    try:
        users_dir = paths.get_users_dir()
    except RuntimeError:
        return {"channels": [], "groups": []}
    return read_mutes(users_dir, user, project)


def write_mutes_of(user: str, project: str, channels: list[str], groups: list[str]) -> dict[str, list[str]]:
    """Replace what *user* muted on *project*; FileNotFoundError when the artist has no folder."""
    return write_mutes(paths.get_users_dir(), user, project, channels, groups)


def is_muted(user: str, project: str, channel: str | None, records: list[Record]) -> bool:
    """True when *user* muted *channel* (None = #general) or its group."""
    return muted_in(read_mutes_of(user, project), channel, records)


def _channels() -> TeamChannels:
    return TeamChannels(folder=team_folder, journal=_PageJournal(), access=_PageAccess(), rights=_ProjectRights())


@contextmanager
def _as_store_error() -> Generator[None]:
    try:
        yield
    except TeamError as exc:
        raise FlowStoreError(str(exc), exc.status) from exc


@cache
def _team_spec() -> DataSpec:
    return DataSpec.model_validate({"id": "team", "fields": list(FIELDS)})


class _PageJournal:
    """The per author journals of the TOOL pages, with the team's fields."""

    def read(self, folder: Path, known_etag: str | None = None) -> dict[str, Any]:
        return page_data.read_records(folder, known_etag)

    def write(self, folder: Path, operations: list[Operation], user: str) -> dict[str, Any]:
        return page_data.write_ops(folder, _team_spec(), operations, user=user)


class _PageAccess:
    """A channel's access read as a TOOL page's access: people by name, or project roles."""

    def restricts(self, text: str) -> bool:
        return not _parse_access(text).is_everyone()

    def admits(self, text: str, user: str, role: str | None) -> bool:
        return page_for(_parse_access(text), user, role)


def _parse_access(text: str) -> Access:
    # json.loads and pydantic both raise a ValueError subclass on a malformed access.
    return Access.model_validate(json.loads(text))


class _ProjectRights:
    """The project roles, read once per question."""

    def standing(self, project: str, user: str) -> Standing:
        roles = roles_api.read_roles(project)
        return Standing(
            manages_channels=roles_api.can(project, _MANAGE_CHANNELS, user=user, roles=roles),
            role=roles_api.role_of(project, user, roles),
        )

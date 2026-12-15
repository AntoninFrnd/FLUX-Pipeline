"""flux_team: channels, groups, reactions, pins, attachments and muted channels of a project's team chat.

Public names are re-exported here; the layers below are the brick's own business.
"""

from flux_team.core.channels import FIELDS, GENERAL, channel_record, is_muted, is_read_only, shown_name
from flux_team.core.errors import TeamError
from flux_team.core.ports import (
    AccessRule,
    ChannelRights,
    EveryoneAccess,
    NoRoles,
    Operation,
    ProjectFolder,
    Record,
    RecordJournal,
    Standing,
)
from flux_team.infrastructure.attachment_files import attach, attached_file
from flux_team.infrastructure.mutes_file import MAX_MUTED, read_mutes, write_mutes
from flux_team.infrastructure.plain_journal import PlainJournal
from flux_team.services.team_channels import TeamChannels

__all__ = [
    "FIELDS",
    "GENERAL",
    "MAX_MUTED",
    "AccessRule",
    "ChannelRights",
    "EveryoneAccess",
    "NoRoles",
    "Operation",
    "PlainJournal",
    "ProjectFolder",
    "Record",
    "RecordJournal",
    "Standing",
    "TeamChannels",
    "TeamError",
    "attach",
    "attached_file",
    "channel_record",
    "is_muted",
    "is_read_only",
    "read_mutes",
    "shown_name",
    "write_mutes",
]

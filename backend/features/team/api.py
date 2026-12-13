"""Public door of team: the only module other code imports from features.team.

Team is the channels of a project (records in the team folder: hidden, read only, announcement)
and the channels each artist muted. The Flows nodes and the activity / flows routers read it
to decide who sees and who may post where.
"""

from __future__ import annotations

from features.team.mutes import is_muted
from features.team.team_meta import channel_record, hidden_channels, is_read_only
from features.team.team_meta import folder as team_folder
from features.team.team_meta import read as read_team

__all__ = ["channel_record", "hidden_channels", "is_muted", "is_read_only", "read_team", "team_folder"]

"""Public door of activity: the only module other code imports from features.activity.

Activity is the project journal (publishes and events), the team chat with its @mentions, and the
personal notification filter (ADR 0045). The functions are already plain and typed enough, so the
door re-exports them; they move behind a rewritten brick at step 7 without their callers changing.
"""

from __future__ import annotations

from features.activity.activity_reader import get_all_events
from features.activity.activity_writer import log_event, log_publish
from features.activity.chat_manager import (
    get_mentions,
    get_user_list,
    parse_pings,
    post_message,
    record_mentions,
    resolve_chat_path,
    send_message,
)
from features.activity.notifications import assignments, publish_entity, reason_for

__all__ = [
    "assignments",
    "get_all_events",
    "get_mentions",
    "get_user_list",
    "log_event",
    "log_publish",
    "parse_pings",
    "post_message",
    "publish_entity",
    "reason_for",
    "record_mentions",
    "resolve_chat_path",
    "send_message",
]

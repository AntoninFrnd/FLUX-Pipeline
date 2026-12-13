"""Public door of calendar: the only module other code imports from features.calendar.

The team calendar of a project (calendar.json: events, proposals the people pinged accept or
postpone) and the publishes of a date range, read from the activity journal.
"""

from __future__ import annotations

from features.calendar.calendar_store import load as load_calendar
from features.calendar.calendar_store import respond as respond_to_proposal
from features.calendar.calendar_store import save as save_calendar
from features.calendar.publishes import publishes_between

__all__ = ["load_calendar", "publishes_between", "respond_to_proposal", "save_calendar"]

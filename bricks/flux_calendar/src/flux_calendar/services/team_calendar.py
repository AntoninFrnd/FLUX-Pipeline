"""The team calendar of a project: calendar.json in the pipe's store, edited by the rules of core.commitments.

A caller loads the document, applies one or more operations, then saves it: the backend does all three in one
executor job so a request never saves a half-edited calendar.
"""

from __future__ import annotations

from flux_calendar.core import commitments
from flux_calendar.core.ports import CalendarStore, Document, Item, SameUser

COLLECTION = "calendar"


class TeamCalendar:
    """Calendars of the pipe, keyed by project name, compared with the pipe's notion of the same artist."""

    def __init__(self, store: CalendarStore, same_user: SameUser) -> None:
        self._store = store
        self._same_user = same_user

    def load(self, project: str) -> Document:
        """The calendar of *project*; an empty one when it was never written."""
        return commitments.with_defaults(self._store.get(COLLECTION, project))

    def save(self, project: str, document: Document) -> None:
        """Write the calendar of *project*; raises OSError when the store refused it."""
        if not self._store.set(COLLECTION, project, document):
            raise OSError("Ecriture calendar.json echouee")

    def create_item(
        self,
        document: Document,
        by: str,
        title: str,
        owner: str,
        start: str,
        end: str | None = None,
        note: str = "",
        link: str = "",
    ) -> Item:
        """A commitment for yourself or a proposal to *owner* (see commitments.create_item)."""
        return commitments.create_item(document, by, title, owner, start, end, note, link, self._same_user)

    def respond(
        self, document: Document, item_id: str, by: str, action: str, start: str | None = None, end: str | None = None
    ) -> Item:
        """Accept, postpone or decline a proposal (see commitments.respond)."""
        return commitments.respond(document, item_id, by, action, start, end, self._same_user)

    def update_item(
        self,
        document: Document,
        item_id: str,
        by: str,
        *,
        title: str | None = None,
        note: str | None = None,
        link: str | None = None,
        start: str | None = None,
        end: str | None = None,
        status: str | None = None,
    ) -> Item:
        """Edit an item; a field left None is kept (see commitments.update_item)."""
        return commitments.update_item(
            document,
            item_id,
            by,
            self._same_user,
            title=title,
            note=note,
            link=link,
            start=start,
            end=end,
            status=status,
        )

    def delete_item(self, document: Document, item_id: str, by: str) -> Item:
        """Remove an item (see commitments.delete_item)."""
        return commitments.delete_item(document, item_id, by, self._same_user)

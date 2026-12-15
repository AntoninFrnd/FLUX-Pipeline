"""The team records of a project, read from and written to its journal by the rules of core.channels.

Channels, groups and pins are written by leads and supervisors only; a reaction is removed only by its author (or a
lead). Who sees a restricted channel is asked of the pipe's access rule and project roles at each call, so an access
or a role changed on another workstation counts at once.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from flux_team.core import channels
from flux_team.core.errors import TeamError
from flux_team.core.ports import AccessRule, ChannelRights, Operation, ProjectFolder, Record, RecordJournal


@dataclass(frozen=True)
class TeamChannels:
    """The team records of the projects of one pipe, with its folders, journal, access rule and roles plugged in."""

    folder: ProjectFolder
    journal: RecordJournal
    access: AccessRule
    rights: ChannelRights

    def read(self, project: str, known_etag: str | None = None) -> dict[str, Any]:
        """{etag, unchanged, records} of *project*; only {etag, unchanged: True} when *known_etag* is current."""
        return self.journal.read(self.folder(project), known_etag)

    def write(self, project: str, operations: list[Operation], user: str, is_lead: bool) -> dict[str, Any]:
        """Append *operations* to *user*'s journal after checking each one: {rids, etag}."""
        folder = self.folder(project)
        records = {record["rid"]: record for record in self.journal.read(folder)["records"]}

        for operation in operations:
            kind = channels.check_operation(operation, records, self.access)
            if kind in channels.LEAD_KINDS and not is_lead:
                raise TeamError("reserve aux leads et superviseurs du projet", 403)
            if operation.get("op") == "del" and kind == "reaction" and not is_lead:
                author = records.get(str(operation.get("rid")), {}).get("_created_by")
                if author and author != user:
                    raise TeamError("on ne retire que sa propre reaction", 403)

        return self.journal.write(folder, operations, user)

    def hidden_channels(self, project: str, user: str, records: list[Record] | None = None) -> set[str]:
        """Channels *user* does not see on *project* (none for whoever manages the channels)."""
        if records is None:
            try:
                records = list(self.read(project)["records"])
            except (OSError, RuntimeError):
                return set()

        restricted = self._restricted_channels(records)
        if not restricted:
            return set()

        standing = self.rights.standing(project, user)
        if standing.manages_channels:
            return set()
        return {name for name, text in restricted.items() if not self.access.admits(text, user, standing.role)}

    def _restricted_channels(self, records: list[Record]) -> dict[str, str]:
        groups = {record["rid"]: record for record in records if record.get("kind") == "group"}
        restricted: dict[str, str] = {}
        for record in records:
            name = record.get("name")
            if record.get("kind") != "channel" or not name or name == channels.GENERAL:
                continue
            text = channels.effective_access(record, groups)
            if text is not None and self._restricts(text):
                restricted[str(name)] = text
        return restricted

    def _restricts(self, text: str) -> bool:
        # A malformed access read back from the journal lets everyone in; only a write refuses it.
        try:
            return self.access.restricts(text)
        except ValueError:
            return False

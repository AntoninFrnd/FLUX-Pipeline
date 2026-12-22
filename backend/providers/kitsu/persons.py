# Kitsu Persons provider: the Zou persons as flux_contracts Persons. Read only.
#
# key         = desktop_login, else first + last name: the same name KitsuEntities writes in
#               Task.assignees (entities._person_name), so a key matches the task assignees
# full_name   = Zou full_name, else first + last name
# departments = labels of the person's ``departments`` ids (data/departments). UNVERIFIED:
#               plain data/persons rows recorded on 2026-11-30 carry no ``departments`` field,
#               so departments stay empty until a live Zou shows where they are listed.
# Persons are studio-wide in Zou (project.team is often empty): every known project lists
# every non-bot person; unknown project = []. Two persons with the same key: first one kept.

from __future__ import annotations

from typing import cast

from flux_contracts import Person

from .client import KitsuClient, Row
from .entities import person_name, rows_by_id, same_name


def _first_and_last(row: Row) -> str:
    first = str(row.get("first_name") or "").strip()
    last = str(row.get("last_name") or "").strip()
    return f"{first} {last}".strip()


class KitsuPersons:
    def __init__(self, client: KitsuClient) -> None:
        self.client = client

    def list_persons(self, project: str) -> list[Person]:
        if not self._knows(project):
            return []
        rows: list[Row] = []
        for row in self.client.get_list("data/persons"):
            if row.get("id") and not row.get("is_bot"):
                rows.append(row)
        departments = (
            rows_by_id(self.client.get_list("data/departments")) if any(r.get("departments") for r in rows) else {}
        )
        people: list[Person] = []
        seen: set[str] = set()
        for row in rows:
            key = person_name(row)
            if key.casefold() in seen:
                continue
            seen.add(key.casefold())
            full = str(row.get("full_name") or "").strip() or _first_and_last(row)

            labels: list[str] = []
            for department in cast("list[object]", row.get("departments") or []):
                if str(department) not in departments:
                    continue
                label = str(departments[str(department)].get("name") or "").strip()
                if label:
                    labels.append(label)

            people.append(
                Person(
                    key=key,
                    full_name=full,
                    email=str(row.get("email") or "").strip(),
                    departments=tuple(labels),
                    id=str(row["id"]),
                )
            )
        return people

    def _knows(self, project: str) -> bool:
        for row in self.client.get_list("data/projects"):  # noqa: SIM110 - two calls a row
            if same_name(row.get("name"), project):
                return True
        return False

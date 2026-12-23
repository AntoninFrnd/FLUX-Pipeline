# Native Persons provider: the FLUX artists (FLUX_ROOT/user_spec/<id>) as flux_contracts Persons.
#
# key       = the artist id (user_spec folder name, FULL UPPERCASE), the name production.json
#             writes in task_details[*].assignee, so a key matches the native Task.assignees
# full_name = first + last name of the artist profile (User.json), "" when unset
# email, departments: FLUX does not store them (empty)
# Only the artists on the project (their role in roles.json); unknown project = [].

from __future__ import annotations

from features.accounts.api import FIRST_NAME_KEY, LAST_NAME_KEY
from features.roles.api import people_of
from flux_contracts import Person
from utils import user_utils
from utils.project_utils import list_projects


class NativePersons:
    def list_persons(self, project: str) -> list[Person]:
        if project not in list_projects():
            return []
        people: list[Person] = []
        for user in people_of(project, user_utils.list_users()):
            if not user_utils.is_valid_user_name(user):
                continue
            data = user_utils.read_user_data(user)
            first = str(data.get(FIRST_NAME_KEY) or "").strip()
            last = str(data.get(LAST_NAME_KEY) or "").strip()
            full = f"{first} {last}".strip()
            people.append(Person(key=user, full_name=full, id=user))
        return people

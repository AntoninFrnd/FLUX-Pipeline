"""Public door of roles: the only module other code imports from features.roles.

Roles are the per-project ranks (junior, artist, lead, supervisor) and the actions each rank may
do, plus the supervisor's password-free entry into another artist's session. Routers and the
notify / team features ask it who may do what before they act.
"""

from __future__ import annotations

from features.roles.project_roles import (
    LEAD,
    SUPERVISOR,
    RoleError,
    can,
    init_project_roles,
    read_roles,
    require,
    role_of,
)
from features.roles.sup_entry import enter_without_password, identity_is_supervisor, is_free_entry

__all__ = [
    "LEAD",
    "SUPERVISOR",
    "RoleError",
    "can",
    "enter_without_password",
    "identity_is_supervisor",
    "init_project_roles",
    "is_free_entry",
    "read_roles",
    "require",
    "role_of",
]

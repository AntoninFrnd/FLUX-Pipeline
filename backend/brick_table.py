# brick_table.py — the HTTP bricks the backend mounts, in mount order.
#
# A module is in routers/, or in the brick that ships its own routes (flux_flows.router).
# Data only, no logic: main.py imports each module by name and mounts its `router`, one
# try/except per row, so one broken brick never stops the backend. scripts/backend.spec
# reads the same rows for PyInstaller (a module imported by name is invisible to its
# static analysis). Becomes the pipe.yaml manifest at bricks step 7.
# Only main.py, scripts/backend.spec and the tests import this module.

from __future__ import annotations

# (name, module, prefix, tag). /dcc/houdini/work stays right after /dcc.
ROUTERS: tuple[tuple[str, str, str, str], ...] = (
    ("dcc", "routers.dcc", "/dcc", "DCC"),
    ("houdini_work", "routers.houdini_work", "/dcc/houdini/work", "HoudiniWork"),
    ("publish", "routers.publish", "/publish", "Publisher"),
    ("actions", "routers.actions", "/actions", "Actions"),
    ("flows_migrate", "routers.flows_migrate", "/flows", "Flows"),
    ("flows", "flux_flows.router", "/flows", "Flows"),
    ("activity", "routers.activity", "/activity", "Activity"),
    ("files", "routers.files", "/files", "Files"),
    ("settings", "routers.settings", "/settings", "Settings"),
    ("accounts", "routers.accounts", "/settings", "Accounts"),
    ("folder_manager", "routers.folder_manager", "/folder", "FolderManager"),
    ("shelf", "routers.shelf", "/shelf", "Shelf"),
    ("usd_assembler", "routers.usd_assembler", "/usd", "UsdAssembler"),
    ("logs", "routers.logs", "/logs", "Logs"),
    ("project", "routers.project", "/project", "Project"),
    ("production", "routers.production", "/production", "Production"),
    ("profile", "routers.profile", "/profile", "Profile"),
    ("entities", "routers.entities", "/entities", "Entities"),
    ("locations", "routers.locations", "/locations", "Locations"),
    ("pipe", "routers.pipe", "/pipe", "Pipe"),
    ("team_calendar", "routers.team_calendar", "/calendar", "Calendar"),
    ("team", "routers.team", "/team", "Team"),
    ("notify", "routers.notify", "/notify", "Notify"),
    ("render", "routers.render", "/render", "Render"),
    ("review", "routers.review", "/review", "Review"),
    ("roles", "routers.roles", "/roles", "Roles"),
    ("system", "routers.system", "/system", "System"),
)

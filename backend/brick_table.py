"""The bricks installed in FLUX: one row each, with its routes, its Flows nodes and its command.

Data only, nothing is imported here: main.py mounts the routers one by one (a broken one never stops the others),
node_packs.py gives the node packs to Flows, flux_cli.py finds the commands, and packaging/backend.spec bundles all
these modules, which PyInstaller cannot see because they are imported by name. What a project uses of it is its own
choice, the `bricks` key of its pipe.yaml (providers/manifest.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import chain
from typing import NamedTuple


class Router(NamedTuple):
    """HTTP routes to mount. *name* is their key in GET /health."""

    name: str
    module: str
    prefix: str
    tag: str


@dataclass(frozen=True)
class Brick:
    """One brick. A row without a *package* is a part of FLUX itself, not a brick a project can name."""

    name: str
    package: str = ""
    routers: tuple[Router, ...] = ()
    node_packs: tuple[str, ...] = ()
    cli: str = "ui.cli"  # module of the package that holds its `main(argv) -> int`
    required: bool = False  # a project cannot switch it off


def _route(name: str, tag: str, prefix: str = "", module: str = "") -> Router:
    """The usual case: routers/<name>.py served on /<name>."""
    return Router(name, module or f"routers.{name}", prefix or f"/{name}", tag)


# In mount order: /work stays right after /dcc.
#
# Required, because the rest of the pipe asks them at every step: accounts (who works), roles (what each may do),
# folders (where the files go, and the project settings file), production (the assets and shots everything is
# attached to), settings (the options of the team and of the workstation), system (logs, updates, cleanup).
BRICKS: tuple[Brick, ...] = (
    Brick("dcc", routers=(_route("dcc", "DCC"), _route("dcc_window", "DccWindow", "/dcc-window"))),
    Brick("work", "flux_work", (_route("work", "Work"),)),
    Brick("publisher", "flux_publisher", (_route("publish", "Publisher"),), ("flux_actions.flow_nodes.dcc_publish",)),
    Brick(
        "actions",
        "",
        (_route("actions", "Actions"),),
        ("flux_actions.flow_nodes.pipeline", "flux_actions.flow_nodes.token_path"),
    ),
    Brick(
        "flows",
        "flux_flows",
        (_route("flows_migrate", "Flows", "/flows"), _route("flows", "Flows", module="flux_flows.ui.router")),
        cli="cli",
    ),
    Brick("activity", "flux_activity", (_route("activity", "Activity"),), ("flux_activity.flow_nodes",)),
    Brick("files", routers=(_route("files", "Files"),)),
    Brick("settings", "flux_settings", (_route("settings", "Settings"),), required=True),
    Brick("accounts", "flux_accounts", (_route("accounts", "Accounts", "/settings"),), required=True),
    Brick("folders", "flux_folders", (_route("folder_manager", "FolderManager", "/folder"),), required=True),
    Brick("shelves", "flux_shelves", (_route("shelf", "Shelf"),)),
    Brick(
        "usd_assembler",
        routers=(
            _route("usd_assembler", "UsdAssembler", "/usd"),
            _route("usd_assembly", "UsdAssembly", "/usd-assembly"),
            _route("usd_render", "UsdRender", "/usd-render"),
        ),
    ),
    Brick("logs", routers=(_route("logs", "Logs"),)),
    Brick("project", routers=(_route("project", "Project"),)),
    Brick(
        "production",
        "flux_production",
        (_route("production", "Production"),),
        ("flux_production.flow_nodes",),
        required=True,
    ),
    Brick("profile", routers=(_route("profile", "Profile"),)),
    Brick("entities", routers=(_route("entities", "Entities"),)),
    Brick("locations", routers=(_route("locations", "Locations"),)),
    Brick("pipe", routers=(_route("pipe", "Pipe"),)),
    Brick(
        "calendar", "flux_calendar", (_route("team_calendar", "Calendar", "/calendar"),), ("flux_calendar.flow_nodes",)
    ),
    Brick("team", "flux_team", (_route("team", "Team"),)),
    Brick("notify", "flux_notify", (_route("notify", "Notify"),)),
    Brick("render", "flux_render", (_route("render", "Render"),), ("flux_render.flow_nodes",)),
    Brick("review", "flux_review", (_route("review", "Review"),)),
    Brick("roles", "flux_roles", (_route("roles", "Roles"),), required=True),
    Brick("system", "flux_system", (_route("system", "System"),), required=True),
    Brick("dispatcher", "flux_dispatcher", node_packs=("flux_dispatcher.flow_nodes",)),
    Brick("importer", "flux_importer"),
    Brick("usd", "flux_usd"),
    Brick("launcher", "flux_launcher", node_packs=("flux_launcher.flow_nodes",)),
)

# The same rows, as each reader needs them.
ROUTERS = tuple(chain.from_iterable(brick.routers for brick in BRICKS))
CLI_MODULES = {brick.name.replace("_", "-"): f"{brick.package}.{brick.cli}" for brick in BRICKS if brick.package}
CLI_MODULES["live"] = "providers.live_cli"  # the live version of a publish: FLUX's own, it needs the whole backend
BRICK_NAMES = tuple(brick.name for brick in BRICKS if brick.package)
REQUIRED_BRICKS = tuple(brick.name for brick in BRICKS if brick.required)

NODE_PACKS: dict[str, str] = {}  # {module: name of its brick}
for _brick in BRICKS:
    NODE_PACKS.update(dict.fromkeys(_brick.node_packs, _brick.name))

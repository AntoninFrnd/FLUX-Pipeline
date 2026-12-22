"""The Flows node packs of the active bricks, and the FLUX wiring each pack needs (ADR 0100 point 2).

A brick ships its nodes in its own package; Flows loads only the packs its host names. The backend
names them here and first plugs into each pack what only FLUX knows (the dispatcher built on the pipe
and project settings, with the Tractor backend; the project folders, plannings and token books of the
production; the feed, chat, artists and Team channel rights of the activity; the launch with the exe
paths of the user settings; the publish journal of the calendar with the FLUX folder tokens; the plan and the
sending of a render through the dispatcher). The packs of flux_actions are backend code and need no wiring.
Becomes part of the pipe.yaml manifest with brick_table.py (bricks step 7, point 5).
It also plugs the ports of the Flows engine itself (flow_ports.py), so a process that calls plug_node_packs has
all Flows needs. main.py calls it at startup, flux_cli.py before `flux flows`, the Flows tests in their setup;
importing this module does nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flow_ports import FluxPrograms, plug_flow_ports

if TYPE_CHECKING:
    from flux_activity import Audience

NODE_PACKS: tuple[str, ...] = (
    "flux_dispatcher.flow_nodes",
    "flux_production.flow_nodes",
    "flux_activity.flow_nodes",
    "flux_launcher.flow_nodes",
    "flux_calendar.flow_nodes",
    "flux_render.flow_nodes",
    "flux_actions.flow_nodes.pipeline",
    "flux_actions.flow_nodes.dcc_publish",
    "flux_actions.flow_nodes.token_path",
)


def plug_node_packs() -> None:
    """Wire each pack to the FLUX backend, then hand the pack list to the Flows node registry."""
    # First, so a pack that fails to load leaves the engine usable.
    plug_flow_ports()

    from features.dispatcher import api as dispatcher_door  # noqa: PLC0415 - wiring happens on call, not on import
    from flux_activity import flow_nodes as activity_nodes  # noqa: PLC0415
    from flux_calendar import flow_nodes as calendar_nodes  # noqa: PLC0415
    from flux_dispatcher import flow_nodes as dispatcher_nodes  # noqa: PLC0415
    from flux_flows.nodes import registry  # noqa: PLC0415
    from flux_launcher import flow_nodes as launcher_nodes  # noqa: PLC0415
    from flux_production import flow_nodes as production_nodes  # noqa: PLC0415
    from flux_render import flow_nodes as render_nodes  # noqa: PLC0415

    # The door's dispatcher is a cached builder: passing the builder (not its result) keeps the
    # cache_clear of the tests and a rebuilt dispatcher visible to the nodes.
    dispatcher_nodes.use_dispatcher(dispatcher_door.dispatcher)
    production_nodes.use_production(FluxProduction())
    activity_nodes.use_activity(FluxActivity())
    launcher_nodes.use_launcher(FluxPrograms().launch_dcc)
    calendar_nodes.use_calendar(FluxCalendar())
    render_nodes.use_render_host(FluxRender())
    registry.use_packs(NODE_PACKS)


class FluxCalendar:
    """The calendar node's host: the publishes of the calendar door and the FLUX folder tokens.

    Each method looks its FLUX function up at call time, so the tests' patches of the door are followed.
    """

    def publishes_between(self, project: str, start: str, end: str) -> list[dict[str, Any]]:
        """Publishes of *project* from *start* to *end* through the calendar door; ValueError on bad dates."""
        from features.calendar import api as calendar_door  # noqa: PLC0415 - read at call time (see class docstring)

        return calendar_door.publishes_between(project, start, end)

    def expand_folder(self, text: str) -> str:
        """A portable folder of the journal as a path of this machine; raises without FLUX_ROOT."""
        from core import paths  # noqa: PLC0415

        return str(paths.from_flux_token(text))


class FluxRender:
    """The RenderShot node's host: the dispatcher door plans the job and sends it, its refusals keep their text."""

    def plan(self, request: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
        """The job of the shot or the USD, and what it renders."""
        from features.dispatcher import api as dispatcher_door  # noqa: PLC0415 - read at call time
        from flux_render.flow_nodes import RenderRefusedError  # noqa: PLC0415

        try:
            return dispatcher_door.plan_render_shot(**request)
        except dispatcher_door.DispatchError as exc:
            raise RenderRefusedError(str(exc)) from exc

    def submit(self, job: Any, project_path: Path | None) -> Mapping[str, Any]:  # noqa: ANN401 - the port's signature
        """Send the job to this workstation or the farm, as the project settings say."""
        from features.dispatcher import api as dispatcher_door  # noqa: PLC0415
        from flux_render.flow_nodes import RenderRefusedError  # noqa: PLC0415

        try:
            return dispatcher_door.submit(job, project_path)
        except dispatcher_door.DispatchError as exc:
            raise RenderRefusedError(str(exc)) from exc


class FluxProduction:
    """The production nodes' host: FLUX_ROOT projects, the production door, core.tokens_store.

    Each method looks its FLUX function up at call time, so a FLUX_ROOT changed in the settings and the
    tests' patches of core.* or the door are followed.
    """

    def project_folder(self, name: str) -> Path:
        """<FLUX_ROOT>/DOSSIER_PROJETS/<name>; raises when FLUX_ROOT is not set."""
        from core import paths  # noqa: PLC0415 - read at call time (see class docstring)

        return paths.get_project_path(name)

    def tokens(self, project_path: Path) -> dict[str, Any]:
        """tokens.json of the project, defaults when absent."""
        from core import tokens_store  # noqa: PLC0415

        return tokens_store.load_tokens(project_path)

    def production(self, name: str) -> dict[str, Any]:
        """The planning of *name* through the production door."""
        from features.production import api as production_door  # noqa: PLC0415

        return production_door.load_production(name)

    def current_user(self) -> str:
        """The FLUX user of this workstation, "" without config."""
        from core import config  # noqa: PLC0415

        try:
            return config.get_current_user() or ""
        except Exception:  # noqa: BLE001 - no config yet: the archive is still made, as an unknown artist
            return ""


class FluxActivity:
    """The activity nodes' host: the activity door (feed, chat, artists) and the Team channels.

    Each method looks its FLUX function up at call time, so the tests' patches of the door are followed.
    """

    def log_event(self, user: str, action: str, project: str, *, filename: str, dest_folder: Path | str | None) -> bool:
        """One event in the project feed through the activity door."""
        from features.activity import api as activity_door  # noqa: PLC0415 - read at call time (see class docstring)

        return activity_door.log_event(user, action, project, filename=filename, dest_folder=dest_folder)

    def post_message(
        self,
        user: str,
        message: str,
        project: str,
        *,
        channel: str | None = None,
        reply_to: str | None = None,
        via: str | None = None,
        audience: Audience | None = None,
    ) -> str | None:
        """A message in the project chat through the activity door; its id, None on failure."""
        from features.activity import api as activity_door  # noqa: PLC0415

        return activity_door.post_message(
            user, message, project, channel=channel, reply_to=reply_to, via=via, audience=audience
        )

    def users(self) -> list[str]:
        """The artists of the pipe (FLUX_ROOT/USER folders)."""
        from features.activity import api as activity_door  # noqa: PLC0415

        return activity_door.get_user_list()

    def channel_audience(self, project: str, channel: str) -> Audience | None:
        """In a restricted channel, only those who see it are mentioned; None for general."""
        if channel == "general":
            return None
        from features.team import api as team_door  # noqa: PLC0415

        def sees_channel(user: str) -> bool:
            return channel not in team_door.hidden_channels(project, user)

        return sees_channel

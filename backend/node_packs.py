"""The Flows node packs of the active bricks, and the FLUX wiring each pack needs (ADR 0100 point 2).

A brick ships its nodes in its own package; Flows loads only the packs its host names. The backend
names them here and first plugs into each pack what only FLUX knows (the dispatcher built on the pipe
and project settings, with the Tractor backend; the project folders, plannings and token books of the
production). Becomes part of the pipe.yaml manifest with brick_table.py (bricks step 7, point 5).
main.py calls plug_node_packs at startup, the Flows tests in their setup; importing this module does
nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

NODE_PACKS: tuple[str, ...] = ("flux_dispatcher.flow_nodes", "flux_production.flow_nodes")


def plug_node_packs() -> None:
    """Wire each pack to the FLUX backend, then hand the pack list to the Flows node registry."""
    from features.dispatcher import api as dispatcher_door  # noqa: PLC0415 - wiring happens on call, not on import
    from flux_dispatcher import flow_nodes as dispatcher_nodes  # noqa: PLC0415
    from flux_flows.nodes import registry  # noqa: PLC0415
    from flux_production import flow_nodes as production_nodes  # noqa: PLC0415

    # The door's dispatcher is a cached builder: passing the builder (not its result) keeps the
    # cache_clear of the tests and a rebuilt dispatcher visible to the nodes.
    dispatcher_nodes.use_dispatcher(dispatcher_door.dispatcher)
    production_nodes.use_production(FluxProduction())
    registry.use_packs(NODE_PACKS)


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

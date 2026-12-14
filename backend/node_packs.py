"""The Flows node packs of the active bricks, and the FLUX wiring each pack needs (ADR 0100 point 2).

A brick ships its nodes in its own package; Flows loads only the packs its host names. The backend
names them here and first plugs into each pack what only FLUX knows (the dispatcher built on the pipe
and project settings, with the Tractor backend). Becomes part of the pipe.yaml manifest with
brick_table.py (bricks step 7, point 5). main.py calls plug_node_packs at startup, the Flows tests in
their setup; importing this module does nothing.
"""

from __future__ import annotations

NODE_PACKS: tuple[str, ...] = ("flux_dispatcher.flow_nodes",)


def plug_node_packs() -> None:
    """Wire each pack to the FLUX backend, then hand the pack list to the Flows node registry."""
    from features.dispatcher import api as dispatcher_door  # noqa: PLC0415 - wiring happens on call, not on import
    from flux_dispatcher import flow_nodes as dispatcher_nodes  # noqa: PLC0415
    from flux_flows.nodes import registry  # noqa: PLC0415

    # The door's dispatcher is a cached builder: passing the builder (not its result) keeps the
    # cache_clear of the tests and a rebuilt dispatcher visible to the nodes.
    dispatcher_nodes.use_dispatcher(dispatcher_door.dispatcher)
    registry.use_packs(NODE_PACKS)

"""What the soft nodes share: the Instance nodes, the bridge client and the reading of its answers."""

from __future__ import annotations

from typing import Any, cast

from dcc import api as dcc_api

from flux_flows.nodes import dcc_common as dc
from flux_flows.nodes.contract import NodeError, Value, Values


def client_for(session: object, soft: str) -> Any:  # noqa: ANN401  <six client classes, no shared base>
    """The existing client of *soft*, on the session's port."""
    try:
        return dcc_api.soft_client(soft, getattr(session, "port", None))
    except KeyError as exc:
        raise NodeError(f"logiciel inconnu {soft}") from exc


def listed_names(rows: Value) -> list[Value]:
    """The names in a bridge answer that lists records or plain names."""
    names: list[Value] = []
    for row in cast("list[Value]", rows or []):
        names.append(cast("Values", row).get("name") if isinstance(row, dict) else str(row))
    return names


def checked_answer(answer: object, what: str) -> Values:
    resp = cast("Values", answer) if isinstance(answer, dict) else {}
    if not (resp.get("ok") or resp.get("status") == "ok"):
        msg = str(resp.get("error") or resp.get("msg") or "echec")
        if msg.lower().startswith("unknown action"):
            msg = "bridge trop ancien pour ce node : réinstalle le bridge depuis FLUX puis relance le logiciel"
        raise NodeError(f"{what} : {msg}")
    return resp


# == Instances ================================================================================

for _soft, _icon, _shelf in (
    ("nuke", "Clapperboard", 210),
    ("painter", "Palette", 230),
    ("designer", "Waypoints", 240),
    ("marvelous", "Shirt", 250),
    ("zbrush", "Brush", 260),
    ("mari", "PaintBucket", 270),
):
    dc.instance_node(_soft, icon=_icon, shelf=_shelf, headless=False)

# event_wiring.py - who listens to the in-process events of core.events, in one place.
#
# Loaded by name by core.events at the first emit of a process (backend or DCC), so the
# emitters (features.activity) never import their consumers. Adding a listener of an
# event = one line here. Listed in packaging/backend.spec hiddenimports (imported by name).

from __future__ import annotations

from typing import Any

from core import events


def _notify_publish(p: dict[str, Any]) -> None:
    from features.notify import api as notify_api  # noqa: PLC0415 - loaded on use

    notify_api.on_publish(p["user"], p["filename"], p["project"])


def _notify_mentions(p: dict[str, Any]) -> None:
    from features.notify import api as notify_api  # noqa: PLC0415 - loaded on use

    notify_api.on_mentions(p["from_user"], p["targets"], p["project"], p["kind"], p["detail"], p["entity"], p["text"])


def _flows_publish(p: dict[str, Any]) -> None:
    # Flows event.on_publish (P5): a no-op without an active OnPublish flow, cut by FLUX_FLOWS_HOOKS=0.
    from flux_flows.infrastructure import events as flows_events  # noqa: PLC0415 - loaded on use

    flows_events.publish_done(p["user"], p["filename"], p["project"], p.get("dest_folder"), soft=p.get("soft", ""))


def wire() -> None:
    events.listen(events.PUBLISH_DONE, _flows_publish)
    events.listen(events.PUBLISH_DONE, _notify_publish)
    events.listen(events.MENTIONS, _notify_mentions)

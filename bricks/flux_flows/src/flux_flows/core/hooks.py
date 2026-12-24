"""Event.on_publish: from a publish that succeeded to the flows waiting for it
(01_ARCHITECTURE §9, arbitration A9).

features.activity.api.log_publish emits core.events PUBLISH_DONE, which
event_wiring hands to flux_flows.infrastructure.events.publish_done. The scheduler listens to it and asks
this module which active flows want that publish. A local event: the flows run on
the backend of the artist who publishes, without the host lock.
type and version come from the name and the extension (publish_record); soft is sent
by the Publisher (log_publish soft=...), else deduced from the extension;
the filters soft / type / name are Houdini style patterns, empty = everything.
R1 retake 10: also mode / task / class / asset / seq / shot / project, read from the FLUX
name (publish_records.publish_infos); log_publish itself is unchanged.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from flux_flows.core.patterns import PatternError, mask
from flux_flows.core.publish_records import NAME_INFO_KEYS, publish_infos, publish_record, type_tags

ON_PUBLISH = "event.on_publish"


def publish_payload(signal: dict[str, Any]) -> dict[str, Any]:
    """Payload of event.on_publish for the publish_done *signal* of events.py."""
    folder, name = signal.get("dest_folder") or "", signal.get("filename") or ""
    path = Path(folder) / name if folder else Path(name)

    record = publish_record(path, user=signal.get("user") or "")
    if signal.get("soft"):
        record["soft"] = signal["soft"]  # sent by the Publisher; else deduced from the extension
    project = signal.get("project") or ""
    infos = publish_infos(
        name,
        soft=record["soft"],
        project=project,
        user=record["user"],
        path=str(path) if folder else "",
        version=record.get("version"),
    )
    return {"publish": record, "project": project, "infos": infos}


def wants(params: dict[str, Any], record: dict[str, Any], infos: dict[str, Any] | None = None) -> bool:
    """The filters of one OnPublish node against a publish (record + infos). Evaluated before
    any run: a publish that does not match creates nothing. A broken pattern = no. Filters: mode
    (any, asset, shot), the name tokens (type, name, ep, seq, shot, step, task, variant), project,
    soft, file_type (also matches "capture") and file."""
    infos = infos if infos is not None else publish_infos(record.get("file") or "", path=record.get("path") or "")
    mode = str(params.get("mode") or "any").strip().lower()
    if mode in ("asset", "shot") and infos.get("mode") != mode:
        return False
    checks = [
        ("soft", [record.get("soft") or ""]),
        ("file_type", type_tags(record)),
        ("file", [record.get("file") or ""]),
    ]
    for key in (*NAME_INFO_KEYS, "project"):
        value = infos.get(key) or ""
        checks.append((key, [str(value)]))
    for key, values in checks:
        text = str(params.get(key) or "").strip()
        if not text:
            continue
        try:
            if not any(mask(text, values)):
                return False
        except PatternError:
            return False
    return True


# Any: an active flow of the scheduler, which imports this module.
def matching(flows: Iterable[Any], signal: dict[str, Any]) -> list[tuple[Any, str, dict[str, Any]]]:
    """(active flow, node id, payload) of every OnPublish node that wants this publish.
    A project flow only hears the publishes of its project."""
    payload = publish_payload(signal)
    out: list[tuple[Any, str, dict[str, Any]]] = []
    for af in flows:
        if af.scope == "project" and af.project and payload["project"] and af.project != payload["project"]:
            continue
        for nid, node in af.flow.nodes.items():
            if node.type == ON_PUBLISH and not node.bypass and wants(node.params, payload["publish"], payload["infos"]):
                out.append((af, nid, payload))
    return out

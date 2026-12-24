"""The publish page made from a flow when the project has not written its own."""

from __future__ import annotations

from typing import Any

# The YAML emitters are the ones of flows, so pages and flows are written alike.
from flux_flows.core.model import (
    FIELD_ID_RE,
    NAME_RE,
    iter_nodes,
)
from flux_flows.core.page_checks import FlowInfo, PageIssue, issue
from flux_flows.core.pages import KIND_FOR_TYPE, PAGE_FORMAT, LayoutItem, Page, Widget

# -- generated Publisher panel (04 §7) ----------------------------------------

PUBLISH_BUTTON = "publish_request"


def publish_flow_name(soft: str) -> str:
    return f"publish_{soft}"


def generated_publish_page(soft: str, label: str, info: FlowInfo | None) -> tuple[Page, list[PageIssue]]:
    """The panel of an extension software: one field per interface input of its flow
    publish_<soft> (order of the interface; link-only inputs such as a session are left
    out), then a Publier button that sends event publish_request (A7: active flow only)."""
    flow_name = publish_flow_name(soft)
    rows: list[LayoutItem] = []
    issues: list[PageIssue] = []
    if info is not None:
        for inp in info.flow.interface.inputs:
            kind = KIND_FOR_TYPE.get(inp.type)
            if kind is None or not FIELD_ID_RE.match(inp.id) or inp.id == PUBLISH_BUTTON:
                continue
            widget: dict[str, Any] = {"id": inp.id, "kind": kind, "label": inp.label or inp.id}
            if inp.default is not None:
                widget["default"] = inp.default
            if kind == "select":
                choices: list[dict[str, str]] = []
                for option in inp.options or []:
                    choices.append({"value": str(option), "label": str(option)})
                widget["options"] = choices
            rows.append(LayoutItem.model_validate({"row": [widget]}))
    # Not a page: the router gives the target (flow publish_<soft>, event
    # publish_request) next to the page; every field id is an interface input id.
    button = Widget.model_validate({"id": PUBLISH_BUTTON, "kind": "button", "label": "Publier", "icon": "send"})
    rows.append(LayoutItem(row=[button]))
    page = Page(
        page=PAGE_FORMAT,
        id=flow_name if NAME_RE.match(flow_name) else "publish_extension",
        label=f"Publish {label}",
        icon="send",
        layout=rows,
    )
    if info is None:
        issues.append(
            issue(
                "P_FLOW_NOT_FOUND",
                PUBLISH_BUTTON,
                f"Le flow `{flow_name}` n'existe pas : un TD le cree (PublishRequest > {label}Instance > "
                f"{label}Publish) dans les flows d'equipe.",
                f"The flow `{flow_name}` does not exist: a TD creates it in the team flows.",
            )
        )
        return page, issues
    if not any(n.type == "event.publish_request" for _, n in iter_nodes(info.flow)):
        issues.append(
            issue(
                "P_PUBLISH_NO_EVENT",
                PUBLISH_BUTTON,
                f"Le flow `{flow_name}` n'a pas de node `publish_request` : le panneau ne peut rien lancer.",
                f"The flow `{flow_name}` has no `publish_request` node: the panel cannot run anything.",
                {"kind": "open_flow", "args": {"flow": flow_name}},
            )
        )
    elif info.valid is False:
        issues.append(
            issue(
                "P_FLOW_INVALID",
                PUBLISH_BUTTON,
                f"Le flow `{flow_name}` est invalide : le bouton ne peut pas le lancer.",
                f"The flow `{flow_name}` is invalid: the button cannot run it.",
                {"kind": "open_flow", "args": {"flow": flow_name}},
            )
        )
    elif not info.active:
        issues.append(
            issue(
                "P_FLOW_INACTIVE",
                PUBLISH_BUTTON,
                f"Le flow `{flow_name}` n'est pas actif : le bouton Publier reste grise.",
                f"The flow `{flow_name}` is not active: the Publish button stays greyed out.",
                {"kind": "activate_flow", "args": {"flow": flow_name}},
            )
        )
    return page, issues

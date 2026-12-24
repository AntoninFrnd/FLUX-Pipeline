"""A page as text: the document written on disk and shown in the editor, always in the same order."""

from __future__ import annotations

from itertools import chain
from typing import Any, cast

import yaml
from pydantic import BaseModel

# The YAML emitters are the ones of flows, so pages and flows are written alike.
from flux_flows.core.model import (
    _flow_style,  # pyright: ignore[reportPrivateUsage]
    _scalar,  # pyright: ignore[reportPrivateUsage]
)
from flux_flows.core.pages import (
    BUILTIN_KIND_OF,
    COMMON_PROPS,
    KIND_PROPS,
    PAGE_FORMAT,
    VALUE_PROPS,
    DataSpec,
    LayoutItem,
    Page,
    Source,
    Widget,
)

# -- emit ---------------------------------------------------------------------

_WIDGET_ORDER = COMMON_PROPS + VALUE_PROPS + tuple(dict.fromkeys(chain.from_iterable(KIND_PROPS.values())))


def _clean(value: object) -> object:
    if isinstance(value, BaseModel):
        return _clean_model(value)
    if isinstance(value, list):
        return [_clean(v) for v in cast("list[object]", value)]
    return value


def _clean_model(model: BaseModel) -> dict[str, Any]:
    return {k: _clean(v) for k, v in model.model_dump(exclude_none=True).items()}


def widget_doc(widget: Widget) -> dict[str, Any]:
    doc: dict[str, Any] = {}
    for key in _WIDGET_ORDER:
        value = getattr(widget, key)
        if value is None or (key in ("label", "tooltip") and value == ""):
            continue
        if (
            key == "source"
            and widget.kind in ("members", "chat")
            and value == Source(builtin=BUILTIN_KIND_OF[widget.kind])
        ):
            continue
        doc[key] = _clean(value)
    return doc


def _data_doc(spec: DataSpec) -> dict[str, Any]:
    doc: dict[str, Any] = {"id": spec.id}
    if spec.label:
        doc["label"] = spec.label
    for key, default in (("kind", "records"), ("per", "project"), ("write", "all")):
        if getattr(spec, key) != default:
            doc[key] = getattr(spec, key)
    if spec.fields:
        fields: list[dict[str, Any]] = []
        for field in spec.fields:
            entry = _clean_model(field)
            if entry.get("required") is False:
                del entry["required"]
            if entry.get("label") == "":
                del entry["label"]
            fields.append(entry)
        doc["fields"] = fields
    return doc


def _emit_layout(out: list[str], items: list[LayoutItem], indent: int) -> None:
    pad = " " * indent
    for item in items:
        if item.folder is not None:
            out.append(f"{pad}- folder: {_flow_style(_clean_model(item.folder))}")
            out.append(f"{pad}  children:" + ("" if item.children else " []"))
            _emit_layout(out, item.children or [], indent + 4)
        else:
            out.append(f"{pad}- row:")
            for widget in item.row or []:
                out.append(f"{pad}    - {_flow_style(widget_doc(widget))}")


def dump_page(page: Page, *, scope: str | None = None) -> str:
    """Stable YAML text. Without ``scope`` it is the canonical content (rev)."""
    out = [f"page: {PAGE_FORMAT}", f"id: {page.id}"]
    if page.label:
        out.append(f"label: {_scalar(page.label)}")
    out.append(f"icon: {_scalar(page.icon)}")
    if scope is not None:
        out.append(f"scope: {scope}")
    if page.description:
        out.append(f"description: {_scalar(page.description)}")
    if page.access is not None and not page.access.is_everyone():
        access = {k: v for k, v in _clean_model(page.access).items() if v}
        out.append(f"access: {_flow_style(access)}")
    out.append("data:" + ("" if page.data else " []"))
    for spec in page.data:
        out.append(f"  - {_flow_style(_data_doc(spec))}")
    out.append("layout:" + ("" if page.layout else " []"))
    _emit_layout(out, page.layout, 2)
    return "\n".join(out) + "\n"


def to_document(page: Page) -> dict[str, Any]:
    """JSON document for the front (same keys as the YAML)."""
    return yaml.safe_load(dump_page(page))

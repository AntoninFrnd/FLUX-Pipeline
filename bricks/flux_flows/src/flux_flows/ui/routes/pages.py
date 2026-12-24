"""Routes of the pages: list, trash, links, click, publish panel, read, save, delete."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from flux_flows.bridges import extension
from flux_flows.core import page_checks, page_text, pages, publish_page
from flux_flows.core.ports import plugged_ports
from flux_flows.infrastructure import events, page_store, runs, store
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.services import (
    engine,
    page_inputs,
    page_links,
    rights,
)
from flux_flows.ui.route_access import call_or_http_error, flow_roots, page_roots, require_right

router = APIRouter()


def _parse_page(doc: dict[str, Any], page_id: str | None = None) -> pages.Page:
    try:
        page = pages.parse_page(doc)
    except pages.PageSchemaError as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc)}) from exc
    if page_id is not None and page.id != page_id:
        raise HTTPException(status_code=400, detail={"message": f"id {page.id} different de l'adresse {page_id}"})
    return page


def _page_issues(page: pages.Page, scope: str | None, user: str | None, project: str | None) -> list[dict[str, Any]]:
    lookup = page_store.flow_lookup(flow_roots(user, project))
    found = page_checks.validate_page(page, page_checks.PageEnv(scope=scope, flow_lookup=lookup))
    return [i.to_dict() for i in found]


def _viewer(user: str | None, project: str | None) -> str | None:
    """Role of *user* on *project* (None without a project)."""
    if not user or not project:
        return None
    return plugged_ports().roles.role_of(project, user)


def _mark_for_me(listed: list[dict[str, Any]], user: str | None, role: str | None) -> None:
    for entry in listed:
        access = entry.get("access")
        entry["for_me"] = pages.page_for(pages.Access(**access) if access else None, user, role)


def _sees(entry: dict[str, Any], current: dict[str, Any]) -> bool:
    # A page is shown to the people / roles ticked on it; who may edit pages of its
    # scope sees it too (under "Other tools"), or nobody could fix its access. FLUX
    # visibility, not secrecy: the page file stays readable on the share.
    return entry["for_me"] or (entry["scope"] in pages.SCOPES and rights.allowed(current, rights.ADMIN, entry["scope"]))


@router.get("/pages")
async def list_pages(project: str | None = None) -> dict[str, Any]:
    """Pages of team and project (TOOL), the shipped templates and whether the user may edit."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = page_roots(project)
    listed = await call_or_http_error(page_store.list_pages, roots)
    role = await asyncio.to_thread(_viewer, current["user"], project)
    _mark_for_me(listed, current["user"], role)
    listed = [e for e in listed if _sees(e, current)]
    templates = await call_or_http_error(page_store.list_templates, roots)
    return {
        "pages": listed,
        "templates": templates,
        "can_edit": {scope: rights.allowed(current, rights.ADMIN, scope) for scope in pages.SCOPES},
    }


class PageValidateBody(BaseModel):
    page: dict[str, Any]
    scope: str | None = None
    project: str | None = None


@router.post("/pages/validate")
async def validate_page(body: PageValidateBody) -> dict[str, Any]:
    """P_* issues of a page being edited (debounced by the page editor, 04 §5)."""
    current = await asyncio.to_thread(rights.current_rights)
    page = _parse_page(body.page)
    issues = await asyncio.to_thread(_page_issues, page, body.scope, current["user"], body.project)
    return {"issues": issues}


@router.get("/pages/trash")
async def list_page_trash(project: str | None = None) -> dict[str, Any]:
    """Deleted pages per scope (team, and project when one is open): the restore list."""
    roots = page_roots(project)
    return {
        scope: await call_or_http_error(page_store.list_trash, roots, scope)
        for scope in pages.SCOPES
        if roots.get(scope) is not None
    }


class PageRestoreBody(BaseModel):
    scope: str
    project: str | None = None


@router.post("/pages/trash/{file}/restore")
async def restore_page(file: str, body: PageRestoreBody) -> dict[str, Any]:
    """The page and its data come back together; 409 if the id is taken again."""
    current = await require_right(rights.ADMIN, body.scope if body.scope in pages.SCOPES else "team")
    done = await call_or_http_error(
        page_store.restore_page, page_roots(body.project), body.scope, file, user=current["user"] or ""
    )
    events.emit(
        {
            "type": "page_changed",
            "page": done["id"],
            "scope": body.scope,
            "project": body.project,
            "rev": done["rev"],
            "by": current["user"],
        }
    )
    return done


@router.get("/pages/links")
async def get_page_links(project: str | None = None) -> dict[str, Any]:
    """Reverse index {flow: [{page, scope, widget, kind, role, button_id | param | output}]} (04 §4)."""
    return await call_or_http_error(page_links.index, page_roots(project))


@router.get("/pages/{page_id}/ports")
async def get_page_ports(page_id: str, project: str | None = None) -> dict[str, Any]:
    """params.ports of an InputsPageReader node on this page (buttons, fields) and its defaults."""
    page = await call_or_http_error(page_inputs.load_page, page_id, project)
    if page is None:
        raise HTTPException(status_code=404, detail={"message": f"page {page_id} introuvable"})
    return {**page_inputs.ports_of(page), "defaults": page_inputs.defaults_of(page), "label": page.label}


@router.get("/pages/{page_id}/flows")
async def get_page_flows(page_id: str, project: str | None = None) -> dict[str, Any]:
    """Who uses this page: ``listeners`` {button: [active flows a click runs]} and ``uses``
    (every flow with an InputsPageReader on it, active or not)."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = flow_roots(current["user"], project)
    return {
        "listeners": await call_or_http_error(page_inputs.listeners, roots, page_id),
        "uses": await call_or_http_error(page_inputs.uses, roots, page_id),
    }


class PageClickBody(BaseModel):
    button: str
    values: dict[str, Any] = {}
    project: str | None = None


@router.post("/pages/{page_id}/click")
async def click_page(page_id: str, body: PageClickBody) -> dict[str, Any]:
    """A page button: every active flow listening to it runs its active version (409 when none)."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = flow_roots(current["user"], body.project)
    targets = (await call_or_http_error(page_inputs.listeners, roots, page_id)).get(body.button) or []
    if not targets:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Aucun flow actif ne reagit a ce bouton : un TD pose un InputsPageReader sur cette page, "
                "relie le bouton et active le flow"
            },
        )
    payload = {"page": page_id, "button": body.button, "values": body.values}
    out: list[dict[str, Any]] = []
    for t in targets:
        flow = (await call_or_http_error(store.read_flow, roots, t["scope"], t["flow"], t["version"]))["flow"]
        folder = runs.runs_dir(t["scope"], project=body.project, user=current["user"])
        new_run = engine.Run(
            flow,
            scope=t["scope"],
            project=body.project,
            user=current["user"],
            version=t["version"],
            event=t["node"],
            values=body.values,
            payload=payload,
            folder=folder,
        )
        record = await engine.manager().submit(new_run)
        out.append(
            {
                "flow": t["flow"],
                "scope": t["scope"],
                "run_id": record["run_id"],
                "status": record["status"],
                "error": record.get("error"),
            }
        )
    return {"runs": out}


@router.get("/pages/publish_panel/{soft}")
async def get_publish_panel(soft: str, project: str | None = None) -> dict[str, Any]:
    """Generated Publisher panel of an extension software (04 §7): fields from the interface
    of its flow publish_<soft>, a Publier button (event publish_request), its issues."""

    current = await asyncio.to_thread(rights.current_rights)

    def work() -> dict[str, Any]:
        ext = extension.get(soft)
        if ext is None or ext.manifest is None:
            raise FlowStoreError(f"logiciel d'extension {soft} inconnu", 404)
        lookup = page_store.flow_lookup(flow_roots(current["user"], project))
        page, issues = publish_page.generated_publish_page(
            soft, ext.manifest.label, lookup(publish_page.publish_flow_name(soft))
        )
        return {
            "soft": soft,
            "flow": publish_page.publish_flow_name(soft),
            "page": page_text.to_document(page),
            "target": {"flow": publish_page.publish_flow_name(soft), "event": publish_page.PUBLISH_BUTTON},
            "issues": [i.to_dict() for i in issues],
        }

    return await call_or_http_error(work)


@router.get("/pages/{page_id}")
async def get_page(page_id: str, scope: str | None = None, project: str | None = None) -> dict[str, Any]:
    """A page (without scope: the winning one, project > team; scope=shipped: a template)."""
    current = await asyncio.to_thread(rights.current_rights)
    roots = page_roots(project)
    if scope is None:
        scope = await call_or_http_error(page_store.resolve, roots, page_id)
        if scope is None:
            raise HTTPException(status_code=404, detail={"message": f"page {page_id} introuvable"})
    got = await call_or_http_error(page_store.read_page, roots, scope, page_id)
    if scope in pages.SCOPES and got["page"].access and not got["page"].access.is_everyone():
        role = await asyncio.to_thread(_viewer, current["user"], project)
        entry = {"scope": scope, "for_me": pages.page_for(got["page"].access, current["user"], role)}
        if not _sees(entry, current):
            raise HTTPException(status_code=404, detail={"message": f"page {page_id} introuvable"})
    issues = await asyncio.to_thread(_page_issues, got["page"], scope, current["user"], project)
    return {
        "id": page_id,
        "scope": scope,
        "rev": got["rev"],
        "page": page_text.to_document(got["page"]),
        "issues": issues,
        "can_edit": scope in pages.SCOPES and rights.allowed(current, rights.ADMIN, scope),
    }


class PageSaveBody(BaseModel):
    scope: str
    project: str | None = None
    page: dict[str, Any]
    base_rev: str | None = None  # rev read by the editor; None = a new page
    force: bool = False


@router.put("/pages/{page_id}")
async def save_page(page_id: str, body: PageSaveBody) -> dict[str, Any]:
    """Save a page (Team TD). Saving with errors is allowed: the page is shown invalid."""
    current = await require_right(rights.ADMIN, body.scope if body.scope in pages.SCOPES else "team")
    page = _parse_page(body.page, page_id)
    roots = page_roots(body.project)
    saved = await call_or_http_error(
        page_store.save_page,
        roots,
        body.scope,
        page,
        user=current["user"] or "",
        base_rev=body.base_rev,
        force=body.force,
    )
    issues = await asyncio.to_thread(_page_issues, page, body.scope, current["user"], body.project)
    events.emit(
        {
            "type": "page_changed",
            "page": page_id,
            "scope": body.scope,
            "project": body.project,
            "rev": saved["rev"],
            "by": current["user"],
        }
    )
    return {**saved, "issues": issues}


@router.delete("/pages/{page_id}")
async def delete_page(page_id: str, scope: str, project: str | None = None) -> dict[str, Any]:
    current = await require_right(rights.ADMIN, scope if scope in pages.SCOPES else "team")
    done = await call_or_http_error(
        page_store.delete_page, page_roots(project), scope, page_id, user=current["user"] or ""
    )
    events.emit(
        {
            "type": "page_changed",
            "page": page_id,
            "scope": scope,
            "project": project,
            "rev": None,
            "by": current["user"],
        }
    )
    return done

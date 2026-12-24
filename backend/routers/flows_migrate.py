"""POST /flows/migrate: the v1 team actions rewritten as team flows.

Apart from the routes of the flux_flows brick because only FLUX has v1 actions; mounted on /flows too
(brick_table.py), so the address did not change. Goes away with v1.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException
from flux_actions import migrate_v1
from flux_flows.infrastructure.store import FlowStoreError
from flux_flows.services import rights
from pydantic import BaseModel

router = APIRouter()


class MigrateBody(BaseModel):
    """What to migrate: everything, or only the report of what would be."""

    dry_run: bool = True


@router.post("/migrate")
async def post_migrate(body: MigrateBody) -> dict[str, Any]:
    """v1 team actions to team flows (Team TD box). dry_run = report only; the originals are untouched."""
    current = await asyncio.to_thread(rights.current_rights)
    try:
        rights.check(current, rights.ADMIN, "team")
        return await asyncio.to_thread(migrate_v1.migrate_team_config, user=current["user"] or "", dry_run=body.dry_run)
    except FlowStoreError as exc:
        raise HTTPException(status_code=exc.status, detail={"message": str(exc), **exc.detail}) from exc

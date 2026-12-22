"""GET /profile: display data of the FLUX keys (bricks milestone 1, step 4, ADR 0096).

Served by the ProfileProvider the registry injects (per project, pipe.yaml). The front reads labels, colors and order
from here instead of its hardcoded maps (step 5). Read only. ?project= is checked through the injected
Entities provider, so a Kitsu-only project is accepted when Kitsu serves Entities.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

# providers first: it puts the flux_contracts brick on sys.path in dev.
from providers import registry

# isort: split
from flux_contracts import Entities, ProfileProvider, split_key

from routers.entities import check_project

router = APIRouter(route_class=registry.ProviderRoute)


@router.get("")
def get_profile(
    project: str | None = None,
    provider: ProfileProvider = Depends(registry.profile),
    entities: Entities = Depends(registry.entities),
) -> dict[str, Any]:
    """Global profile, or merged with *project*'s tokens. Entries sorted by domain,
    then order, then key; each carries its split ``domain`` / ``value``."""
    if project:
        check_project(entities, project)
    profile = provider.get_profile(project or None)
    entries: list[dict[str, Any]] = []
    for entry in profile.entries.values():
        domain, value = split_key(entry.key)
        entries.append(
            {
                "key": entry.key,
                "domain": domain,
                "value": value,
                "label": entry.label,
                "plural": entry.plural or entry.label,
                "icon": entry.icon,
                "color": entry.color,
                "order": entry.order,
            }
        )
    entries.sort(key=lambda e: (e["domain"], e["order"], e["key"]))
    return {"project": project or None, "entries": entries}

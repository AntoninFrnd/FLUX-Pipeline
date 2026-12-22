# Kitsu vocabulary -> FLUX profile keys.
#
# Default: the key value is Kitsu's short_name (or name) in the case of its domain, like
# the native provider: type and step values are FLUX token values, lower case,
# statuses are upper-case codes (``Modeling``/short ``MOD`` -> ``step:mod``,
# ``Character`` -> ``type:character``, ``wip`` -> ``status:WIP``). A pipe that wants
# the FLUX norm on Kitsu passes maps keyed by the Kitsu name or short_name
# (``type_map={"Character": "char"}``, ``step_map={"Modeling": "geo"}``).

from __future__ import annotations

from collections.abc import Mapping

from flux_contracts import make_key


def _clean(text: object) -> str:
    return str(text or "").strip()


class KitsuVocab:
    def __init__(
        self,
        type_map: Mapping[str, str] | None = None,
        step_map: Mapping[str, str] | None = None,
        status_map: Mapping[str, str] | None = None,
    ) -> None:
        self._maps = {"type": dict(type_map or {}), "step": dict(step_map or {}), "status": dict(status_map or {})}

    def key(self, domain: str, row: Mapping[str, object]) -> str | None:
        """Profile key of a Kitsu asset type / task type / task status row, None if unnamed."""
        name, short = _clean(row.get("name")), _clean(row.get("short_name"))
        mapping = self._maps[domain]
        for candidate in (short, name):
            if candidate and candidate in mapping:
                return make_key(domain, mapping[candidate])
        value = short or name
        value = value.upper() if domain == "status" else value.lower()
        return make_key(domain, value) if value else None

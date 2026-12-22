# Kitsu Profile provider: display data of the keys the Kitsu Entities provider emits.
#
#   entity:asset|episode|sequence|shot  fixed labels (Kitsu has no rename for these)
#   type:*    asset types (label = Kitsu name)
#   step:*    task types (label = name, color, order = priority)
#   status:*  task statuses (label = name, color)
# A project profile is the global one: Kitsu's per-project subsets of task types and
# statuses only hide keys, and the contract wants project >= global.

from __future__ import annotations

from flux_contracts import Profile, ProfileEntry, make_key

from .client import KitsuClient
from .vocab import KitsuVocab

_ENTITY = (
    ("asset", "Asset", "Assets"),
    ("episode", "Episode", "Episodes"),
    ("sequence", "Sequence", "Sequences"),
    ("shot", "Shot", "Shots"),
)


class KitsuProfile:
    def __init__(self, client: KitsuClient, vocab: KitsuVocab | None = None) -> None:
        self.client = client
        self.vocab = vocab or KitsuVocab()

    def get_profile(self, project: str | None = None) -> Profile:
        entries: dict[str, ProfileEntry] = {}
        for order, (value, label, plural) in enumerate(_ENTITY):
            key = make_key("entity", value)
            entries[key] = ProfileEntry(key, label, plural, order=order)
        sources = (("type", "data/asset-types"), ("step", "data/task-types"), ("status", "data/task-status"))
        for domain, path in sources:
            for index, row in enumerate(self.client.get_list(path)):
                key = self.vocab.key(domain, row)
                if key is None or key in entries:
                    continue
                entries[key] = ProfileEntry(
                    key,
                    str(row.get("name") or key.split(":", 1)[1]),
                    color=str(row.get("color") or ""),
                    order=int(row.get("priority") or index) if domain == "step" else index,
                )
        return Profile(entries)

"""Values kept a few seconds, so a DCC menu refresh does not rescan a project folder on a share."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar, cast

Value = TypeVar("Value")


class TtlCache:
    """Answers by key, each kept for its own number of seconds."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._entries: dict[str, tuple[float, object]] = {}

    def get(self, key: str, compute: Callable[[], Value], seconds: float) -> Value:
        """The kept answer of *key*, or a fresh *compute()* kept *seconds* from now."""
        now = self._clock()
        kept = self._entries.get(key)
        if kept is not None and now < kept[0]:
            return cast("Value", kept[1])

        value = compute()
        self._entries[key] = (now + seconds, value)
        return value

    def clear(self) -> None:
        """Forget every answer (tests, or after a publish)."""
        self._entries.clear()

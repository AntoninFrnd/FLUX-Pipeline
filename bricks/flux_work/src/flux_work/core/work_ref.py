"""Which work a folder of versions belongs to: the entity, the software and the step."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WorkRef:
    """A work of the project. *type* and *name* are empty for a shot, *seq* and *shot* for an asset.

    An empty *shot* with a *seq* is the work of the whole sequence. *task* is a step of the project: the artists and
    the scenes saved in Houdini call it a task.
    """

    project: str
    task: str
    software: str = "houdini"
    type: str = ""
    name: str = ""
    seq: str = ""
    shot: str = ""

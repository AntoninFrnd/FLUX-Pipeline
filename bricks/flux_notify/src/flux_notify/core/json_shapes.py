"""Typed views of loose JSON values (settings, production documents, Discord payloads). Pure, no I/O."""

from __future__ import annotations

from typing import Any, cast

from flux_runtime.json_files import JsonEntry


def entry(value: object) -> JsonEntry:
    """*value* when it is a JSON object, else {}."""
    return cast("JsonEntry", value) if isinstance(value, dict) else {}


def rows(value: object) -> list[Any]:
    """*value* when it is a JSON array, else []."""
    return cast("list[Any]", value) if isinstance(value, list) else []


def entries(value: object) -> list[JsonEntry]:
    """The JSON objects of the array *value*."""
    return [cast("JsonEntry", row) for row in rows(value) if isinstance(row, dict)]

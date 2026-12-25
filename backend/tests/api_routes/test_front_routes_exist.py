# Every address the front calls exists in the backend: a wrong one only shows as "Not Found" once the artist clicks.

from __future__ import annotations

import re
import unittest
from pathlib import Path

from main import app

CLIENT = Path(__file__).resolve().parents[3] / "app" / "src" / "api" / "client.ts"
CALL = re.compile(r"""['"](GET|POST|PUT|PATCH|DELETE)['"],\s*([`'"])(/.*?)\2""", re.DOTALL)
OPTIONAL_QUERY = re.compile(r"\$\{[^}]*\?.*", re.DOTALL)
PLACEHOLDER = re.compile(r"\$?\{[^}]*\}")


def _parts(address: str) -> list[str]:
    """The folders of the address without its query, every variable one written {}."""
    path = PLACEHOLDER.sub("{}", OPTIONAL_QUERY.sub("", address)).split("?")[0]
    return path.strip("/").split("/")


def _same_address(front: list[str], route: list[str]) -> bool:
    if len(front) != len(route):
        return False
    return all(a == b or "{}" in (a, b) for a, b in zip(front, route, strict=True))


class FrontRoutesExistTest(unittest.TestCase):
    def test_every_front_address_has_a_route(self) -> None:
        routes: dict[str, list[list[str]]] = {}
        for path, methods in app.openapi()["paths"].items():
            for method in methods:
                routes.setdefault(method.upper(), []).append(_parts(path))

        calls = CALL.findall(CLIENT.read_text(encoding="utf-8"))
        self.assertGreater(len(calls), 100)
        missing: set[str] = set()
        for method, _quote, address in calls:
            front = _parts(address)
            if not any(_same_address(front, route) for route in routes[method]):
                missing.add(f"{method} {address}")
        self.assertEqual(sorted(missing), [])


if __name__ == "__main__":
    unittest.main()

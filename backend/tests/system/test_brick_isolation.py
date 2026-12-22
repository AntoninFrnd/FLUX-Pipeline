# Brick failure isolation at load (ADR 0099 point 2, bricks step 4b): main.py mounts the
# routers of brick_table.ROUTERS one by one, a broken one is reported "down" and the rest
# still serve; backend.spec bundles the same rows. Every brick of bricks/ with a command has its row.

from __future__ import annotations

import importlib
import importlib.util
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

import brick_table
import main

_BACKEND = Path(__file__).resolve().parents[2]
_SPEC = _BACKEND.parent / "packaging" / "backend.spec"
_BROKEN = "flux_broken_brick_fixture"
_NO_ROUTER = "flux_no_router_brick_fixture"


class BrokenBrickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tmp.name)
        (root / f"{_BROKEN}.py").write_text(
            textwrap.dedent('raise RuntimeError("brick exploded at import")\n'), encoding="utf-8")
        (root / f"{_NO_ROUTER}.py").write_text("value = 1\n", encoding="utf-8")
        sys.path.insert(0, str(root))

    @classmethod
    def tearDownClass(cls) -> None:
        sys.path.remove(cls._tmp.name)
        for name in (_BROKEN, _NO_ROUTER):
            sys.modules.pop(name, None)
        cls._tmp.cleanup()

    def test_broken_brick_is_down_and_others_still_serve(self) -> None:
        app = FastAPI()
        rows = (
            ("logs", "routers.logs", "/logs", "Logs"),
            ("broken", _BROKEN, "/broken", "Broken"),
            ("no_router", _NO_ROUTER, "/no_router", "NoRouter"),
            ("roles", "routers.roles", "/roles", "Roles"),
        )
        with self.assertLogs(main.log, level="ERROR"):
            states = main.mount_bricks(app, rows)
        self.assertEqual(list(states), ["logs", "broken", "no_router", "roles"])
        self.assertEqual(states["logs"], {"state": "up", "error": None})
        self.assertEqual(states["roles"]["state"], "up")
        self.assertEqual(states["broken"]["state"], "down")
        self.assertIn("brick exploded at import", states["broken"]["error"])
        self.assertEqual(states["no_router"]["state"], "down")
        self.assertIn("AttributeError", states["no_router"]["error"])

        # Read from the schema: recent FastAPI versions no longer list the paths of a mounted router in app.routes.
        paths = set(app.openapi()["paths"])
        self.assertFalse(any(p.startswith(("/broken", "/no_router")) for p in paths))
        self.assertTrue(any(p.startswith("/roles") for p in paths))
        client = TestClient(app)
        self.assertEqual(client.get("/logs").status_code, 200)
        self.assertEqual(client.get("/broken").status_code, 404)


class RealBricksTests(unittest.TestCase):
    def test_health_lists_every_brick_up(self) -> None:
        body = TestClient(main.app).get("/health").json()
        self.assertTrue(body["ok"])
        self.assertEqual(list(body["bricks"]), [row[0] for row in brick_table.ROUTERS])
        down = {k: v["error"] for k, v in body["bricks"].items() if v["state"] != "up"}
        self.assertEqual(down, {}, "bricks failed to load")

    def test_every_router_module_is_in_the_table(self) -> None:
        on_disk = {f"routers.{p.stem}" for p in (_BACKEND / "routers").glob("*.py")
                   if p.stem != "__init__"}
        in_table = [row[1] for row in brick_table.ROUTERS]
        self.assertEqual(len(in_table), len(set(in_table)), "duplicate module in the table")
        in_bricks = {name for name in in_table if not name.startswith("routers.")}
        self.assertEqual(on_disk, set(in_table) - in_bricks, "router module missing from brick_table.ROUTERS")
        for name in in_bricks:
            brick = name.split(".")[0]
            source = Path(importlib.import_module(name).__file__)
            self.assertTrue(source.is_relative_to(_BACKEND.parent / "bricks" / brick / "src"), name)

    def test_spec_bundles_the_table(self) -> None:
        text = _SPEC.read_text(encoding="utf-8")
        self.assertRegex(text, r"from brick_table import .*ROUTERS")
        hidden = text.split("hidden = (", 1)[1].split("\n)", 1)[0]
        self.assertIn("+ router_modules", hidden)

    def test_every_brick_with_a_command_has_its_row(self) -> None:
        bricks = _BACKEND.parent / "bricks"
        on_disk = {path.name for path in bricks.iterdir()
                   if any((path / "src" / path.name / cli).is_file() for cli in ("ui/cli.py", "cli.py"))}
        rows = [brick.package for brick in brick_table.BRICKS if brick.package]
        self.assertEqual(sorted(rows), sorted(on_disk))
        for module in (*brick_table.CLI_MODULES.values(), *brick_table.NODE_PACKS):
            self.assertIsNotNone(importlib.util.find_spec(module), module)
        self.assertFalse([brick.name for brick in brick_table.BRICKS if brick.required and not brick.package])


if __name__ == "__main__":
    unittest.main()

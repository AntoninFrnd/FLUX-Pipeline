# pipe.yaml manifest (bricks milestone 2): parsing rules and the per-project registry,
# down to the contract routes (no file = native, Kitsu wired by the file, broken = 503).

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

import providers  # noqa: F401  (flux_contracts on sys.path)
from brick_table import BRICK_NAMES, REQUIRED_BRICKS
from providers import registry
from providers.kitsu import KitsuClient, KitsuEntities, KitsuProfile
from providers.manifest import NATIVE, ManifestError, load_manifest, parse_manifest
from providers.native import NativeEntities, NativeLocations, NativeProfile

PAYLOADS = json.loads((Path(__file__).parents[1] / "providers_kitsu" / "zou_demo.json")
                      .read_text(encoding="utf-8"))
API = "http://kitsu.test/api"
ENV = "FLUX_TEST_KITSU_TOKEN"
KITSU_YAML = f"""
version: 1
providers:
  entities: kitsu
  profile: kitsu
kitsu:
  url: http://kitsu.test
  token_env: {ENV}
  step_map: {{Modeling: GEO}}
"""


def _fake_transport(method, url, headers, body):
    if headers.get("Authorization") != "Bearer tok":
        return 401, None
    path = url[len(API) + 1:]
    return (200, PAYLOADS[path]) if path in PAYLOADS else (404, None)


def _fake_client(url, token=None):
    return KitsuClient(url, token=token, transport=_fake_transport)


class ParseManifest(unittest.TestCase):
    def test_empty_is_native(self) -> None:
        self.assertIs(parse_manifest(None), NATIVE)
        self.assertEqual(parse_manifest({}).provider("entities"), "native")

    def test_kitsu(self) -> None:
        import yaml

        m = parse_manifest(yaml.safe_load(KITSU_YAML))
        self.assertEqual(m.provider("entities"), "kitsu")
        self.assertEqual(m.provider("locations"), "native")
        self.assertEqual(m.kitsu.url, "http://kitsu.test")
        self.assertEqual(m.kitsu.token_env, ENV)
        self.assertEqual(dict(m.kitsu.step_map), {"Modeling": "GEO"})

    def test_rejected(self) -> None:
        bad = [
            [],                                                     # not a table
            {"version": 2},
            {"provider": {}},                                       # typo at the root
            {"providers": {"entity": "kitsu"}},                     # unknown contract
            {"providers": {"entities": "shotgrid"}},                # unknown provider
            {"providers": {"locations": "kitsu"}},                  # Kitsu has no locations
            {"providers": {"entities": "kitsu"}},                   # no kitsu section
            {"providers": {"entities": "kitsu"}, "kitsu": {"token_env": ENV}},
            {"providers": {"entities": "kitsu"}, "kitsu": {"url": "http://k"}},
            {"kitsu": {"url": "http://k", "token_env": ENV, "token": "secret"}},
            {"kitsu": {"url": "http://k", "token_env": ENV, "step_map": {"a": 1}}},
        ]
        for data in bad:
            with self.subTest(data=data), self.assertRaises(ManifestError):
                parse_manifest(data)

    def test_bricks(self) -> None:
        self.assertEqual(parse_manifest(None).bricks, BRICK_NAMES)
        self.assertEqual(parse_manifest({"version": 1}).bricks, BRICK_NAMES)
        chosen = parse_manifest({"bricks": ["review", *REQUIRED_BRICKS, "flows"]}).bricks
        self.assertEqual(chosen, tuple(n for n in BRICK_NAMES if n in {"review", "flows", *REQUIRED_BRICKS}))

    def test_bricks_mistakes_are_named(self) -> None:
        without_roles = [name for name in BRICK_NAMES if name != "roles"]
        for names, said in ((None, "liste"), ("flows", "liste"), ([*BRICK_NAMES, "reviews"], "reviews"),
                            ([*BRICK_NAMES, {"flows": True}], "flows"), ([*BRICK_NAMES, "dcc"], "dcc"),
                            (without_roles, "garder roles"), ([], "accounts")):
            with self.subTest(names=names), self.assertRaisesRegex(ManifestError, said):
                parse_manifest({"bricks": names})

    def test_token_from_env_only(self) -> None:
        m = parse_manifest({"providers": {"entities": "kitsu"},
                            "kitsu": {"url": "http://k", "token_env": ENV}})
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ENV, None)
            with self.assertRaises(ManifestError):
                m.kitsu.token()
        with mock.patch.dict(os.environ, {ENV: " tok "}):
            self.assertEqual(m.kitsu.token(), "tok")

    def test_load_missing_and_invalid_yaml(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pipe.yaml"
            self.assertIs(load_manifest(path), NATIVE)
            path.write_text("providers: [unclosed", encoding="utf-8")
            with self.assertRaises(ManifestError):
                load_manifest(path)


class _RootCase(unittest.TestCase):
    """Temp FLUX root with project folders Demo (FLUX name = Kitsu name) and NATIVE."""

    def setUp(self) -> None:
        import tempfile

        self._tmp = tempfile.TemporaryDirectory(prefix="flux_manifest_", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name).resolve()
        self.projects = self.root / "DOSSIER_PROJETS"
        (self.projects / "Demo").mkdir(parents=True)
        (self.projects / "NATIVE").mkdir()
        patches = [
            mock.patch("core.paths.get_flux_root", return_value=self.root),
            mock.patch.object(registry, "KitsuClient", _fake_client),
            mock.patch.dict(os.environ, {ENV: "tok"}),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        registry.clear_cache()
        self.addCleanup(registry.clear_cache)
        self.addCleanup(self._tmp.cleanup)

    def write(self, project: str, text: str) -> None:
        path = self.projects / project / "pipe.yaml"
        path.write_text(text, encoding="utf-8")
        # Force a new mtime even on a coarse filesystem clock.
        st = path.stat()
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))


class RegistryPerProject(_RootCase):
    def test_no_project_or_no_file_is_native(self) -> None:
        self.assertIsInstance(registry.entities(None), NativeEntities)
        self.assertIsInstance(registry.profile(None), NativeProfile)
        self.assertIsInstance(registry.entities("NATIVE"), NativeEntities)
        self.assertIsInstance(registry.entities("Unknown"), NativeEntities)

    def test_not_a_folder_name_is_native(self) -> None:
        for name in ("..", "a/b", "a\\b", "."):
            with self.subTest(name=name):
                self.assertIsNone(registry.manifest_path(name))
                self.assertIsInstance(registry.entities(name), NativeEntities)

    def test_kitsu_project(self) -> None:
        self.write("Demo", KITSU_YAML)
        self.assertIsInstance(registry.entities("Demo"), KitsuEntities)
        self.assertIsInstance(registry.profile("Demo"), KitsuProfile)
        self.assertIsInstance(registry.locations("Demo"), NativeLocations)
        self.assertIsInstance(registry.entities("NATIVE"), NativeEntities)

    def test_cached_until_the_file_changes(self) -> None:
        self.write("Demo", KITSU_YAML)
        first = registry.entities("Demo")
        self.assertIs(registry.entities("Demo"), first)
        self.write("Demo", "version: 1\n")
        self.assertIsInstance(registry.entities("Demo"), NativeEntities)
        (self.projects / "Demo" / "pipe.yaml").unlink()
        self.assertIsInstance(registry.entities("Demo"), NativeEntities)

    def test_token_change_rebuilds(self) -> None:
        self.write("Demo", KITSU_YAML)
        first = registry.entities("Demo")
        with mock.patch.dict(os.environ, {ENV: "other"}):
            self.assertIsNot(registry.entities("Demo"), first)

    def test_broken_manifest_is_503(self) -> None:
        from fastapi import HTTPException

        self.write("Demo", "providers: {entities: shotgrid}\n")
        for dep in (registry.entities, registry.locations, registry.profile):
            with self.subTest(dep=dep.__name__), self.assertRaises(HTTPException) as ctx:
                dep("Demo")
            self.assertEqual(ctx.exception.status_code, 503)
            self.assertIn("shotgrid", ctx.exception.detail)
        self.assertIsInstance(registry.entities("NATIVE"), NativeEntities)

    def test_missing_token_is_503(self) -> None:
        from fastapi import HTTPException

        self.write("Demo", KITSU_YAML)
        os.environ.pop(ENV)
        with self.assertRaises(HTTPException) as ctx:
            registry.entities("Demo")
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertIn(ENV, ctx.exception.detail)
        os.environ[ENV] = "tok"
        self.assertIsInstance(registry.entities("Demo"), KitsuEntities)


class ManifestRoutes(_RootCase):
    """The routes pick the provider from the project in the URL, no override."""

    def setUp(self) -> None:
        super().setUp()
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from routers import entities, locations, profile

        app = FastAPI()
        app.include_router(entities.router, prefix="/entities")
        app.include_router(locations.router, prefix="/locations")
        app.include_router(profile.router, prefix="/profile")
        self.http = TestClient(app)

    def test_kitsu_project_served_by_kitsu(self) -> None:
        self.write("Demo", KITSU_YAML)
        resp = self.http.get("/entities/Demo")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn("Utah", {e["ref"]["name"] for e in resp.json()["entities"]})
        resp = self.http.get("/profile", params={"project": "Demo"})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn("entity:episode", {e["key"] for e in resp.json()["entries"]})

    def test_broken_manifest_route_is_503(self) -> None:
        self.write("Demo", "nope: 1\n")
        for url, params in (("/entities/Demo", None), ("/profile", {"project": "Demo"}),
                            ("/locations/Demo/asset/Utah/versions", {"step": "GEO"})):
            with self.subTest(url=url):
                resp = self.http.get(url, params=params)
                self.assertEqual(resp.status_code, 503, resp.text)
                self.assertIn("nope", resp.json()["detail"])

    def test_profile_without_project_is_native(self) -> None:
        self.write("Demo", "nope: 1\n")
        self.assertEqual(self.http.get("/profile").status_code, 200)


class PipeRoute(_RootCase):
    """GET /pipe/{project} tells the front which provider serves the project."""

    def setUp(self) -> None:
        super().setUp()
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from routers import pipe

        app = FastAPI()
        app.include_router(pipe.router, prefix="/pipe")
        self.http = TestClient(app)

    def get(self, project: str) -> dict:
        resp = self.http.get(f"/pipe/{project}")
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()

    def test_no_file_is_native(self) -> None:
        body = self.get("NATIVE")
        self.assertFalse(body["manifest"])
        self.assertTrue(body["native"])
        self.assertEqual(body["providers"], {"entities": "native", "profile": "native",
                                             "locations": "native"})
        self.assertIsNone(body["kitsu"])
        self.assertIsNone(body["error"])
        self.assertEqual(body["bricks"], list(BRICK_NAMES))

    def test_active_bricks(self) -> None:
        self.write("Demo", f"bricks: [{', '.join(REQUIRED_BRICKS)}, flows]\n")
        body = self.get("Demo")
        self.assertEqual(set(body["bricks"]), {*REQUIRED_BRICKS, "flows"})
        self.assertTrue(body["native"])
        self.write("Demo", "bricks: [flows]\n")
        self.assertIn("accounts", self.get("Demo")["error"])

    def test_kitsu_project(self) -> None:
        self.write("Demo", KITSU_YAML)
        body = self.get("Demo")
        self.assertTrue(body["manifest"])
        self.assertFalse(body["native"])
        self.assertEqual(body["providers"]["entities"], "kitsu")
        self.assertEqual(body["providers"]["locations"], "native")
        self.assertEqual(body["kitsu"]["token_env"], ENV)
        self.assertTrue(body["kitsu"]["token_set"])
        self.assertNotIn("tok", str(body["kitsu"]).replace("token", ""))
        self.assertIsNone(body["error"])

    def test_missing_token_is_reported(self) -> None:
        self.write("Demo", KITSU_YAML)
        with mock.patch.dict(os.environ, {ENV: ""}):
            body = self.get("Demo")
        self.assertFalse(body["kitsu"]["token_set"])
        self.assertIn(ENV, body["error"])
        self.assertFalse(body["native"])

    def test_broken_file_is_reported(self) -> None:
        self.write("Demo", "nope: 1\n")
        body = self.get("Demo")
        self.assertIn("nope", body["error"])
        self.assertFalse(body["native"])

    def test_bad_name_is_400(self) -> None:
        self.assertEqual(self.http.get("/pipe/%2E%2E").status_code, 400)


if __name__ == "__main__":
    unittest.main()

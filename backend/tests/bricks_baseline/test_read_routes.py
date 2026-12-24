# Bricks milestone 1, step 1 (ADR 0096): golden responses of the asset browser read path.
# These GET routes must answer the same JSON before and after the contracts / native
# provider refactor (steps 2 to 6). Regenerate only for an intended change:
# FLUX_REGEN_GOLDEN=1 python -m unittest discover -s tests/bricks_baseline -t .

from __future__ import annotations

import unittest

from tests.bricks_baseline._fixture import PROJECT, BaselineProject, check_golden, normalize


class ReadRoutesBaseline(unittest.TestCase):
    def setUp(self) -> None:
        self.env = BaselineProject()
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = self.env.client()

    def _get(self, url: str, **params):
        r = self.client.get(url, params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return normalize(r.json(), self.env.root)

    def test_production(self) -> None:
        check_golden(self, "production", self._get(f"/production/{PROJECT}"))

    def test_production_etag_304(self) -> None:
        first = self.client.get(f"/production/{PROJECT}")
        etag = first.headers.get("ETag")
        self.assertTrue(etag)
        again = self.client.get(f"/production/{PROJECT}", headers={"If-None-Match": etag})
        self.assertEqual(again.status_code, 304)

    def test_usd_library(self) -> None:
        check_golden(self, "usd_library", self._get("/usd/library", project=PROJECT))

    def test_usd_asset(self) -> None:
        check_golden(self, "usd_asset_utah", self._get("/usd/asset", name="utah", project=PROJECT))

    def test_browse_root(self) -> None:
        check_golden(self, "browse_root", self._get(f"/files/projects/{PROJECT}/browse"))

    def test_browse_publish_folder(self) -> None:
        check_golden(self, "browse_utah_geo_modeling_main",
                     self._get(f"/files/projects/{PROJECT}/browse", subpath="assets/char/utah/geo/modeling/main"))

    def test_browse_unknown_project_404(self) -> None:
        self.assertEqual(self.client.get("/files/projects/NOPE/browse").status_code, 404)

    def test_browse_escape_403(self) -> None:
        r = self.client.get(f"/files/projects/{PROJECT}/browse", params={"subpath": "../.."})
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()

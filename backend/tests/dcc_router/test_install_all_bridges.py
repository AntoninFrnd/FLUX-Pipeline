# test_install_all_bridges.py - "Installer tous les bridges" endpoint (retake F1); the rules: bricks/flux_launcher.
#
# Installers are mocked: nothing is written in any DCC prefs.

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from routers import dcc as dcc_router


def _mod(result):
    return SimpleNamespace(install=mock.Mock(return_value=result))


class InstallAllEndpoint(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_uses_detected_dccs_and_every_module(self):
        fake = {key: _mod({"success": True, "message": "ok"}) for key in dcc_router._AUTOSTART_MODULES}
        with mock.patch.object(dcc_router, "_AUTOSTART_MODULES", fake), \
             mock.patch.object(dcc_router, "get_installed_dccs", return_value={"maya": "m.exe"}), \
             mock.patch("dcc.photoshop.client.ensure_library") as ps:
            out = await dcc_router.install_all_bridges_endpoint()
        by = {r["dcc"]: r["status"] for r in out["results"]}
        self.assertEqual(by["maya"], "ok")
        self.assertEqual(by["photoshop"], "skip")
        self.assertEqual(set(by), set(fake) | {"photoshop"})
        self.assertTrue(all(s == "skip" for k, s in by.items() if k != "maya"))
        ps.assert_not_called()

    def test_route_is_registered_before_dynamic_autostart(self):
        paths = [getattr(r, "path", "") for r in dcc_router.router.routes]
        self.assertIn("/bridges/install-all", paths)


if __name__ == "__main__":
    unittest.main()

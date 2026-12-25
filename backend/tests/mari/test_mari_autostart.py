# test_mari_autostart.py - Mari bridge lands in Mari's real user scripts dir.

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dcc.mari import autostart


class MariScriptsDir(unittest.TestCase):
    def test_default_is_documents_mari_scripts(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FLUX_MARI_SCRIPTS_DIR", None)
            os.environ.pop("MARI_SCRIPT_PATH", None)
            with mock.patch.object(autostart, "_documents_dir", return_value=Path("D:/Docs")):
                self.assertEqual(autostart._scripts_dir(), Path("D:/Docs/Mari/Scripts"))

    def test_mari_script_path_env_wins(self):
        env = {"MARI_SCRIPT_PATH": f"E:/studio/mari{os.pathsep}F:/other"}
        with mock.patch.dict(os.environ, env):
            os.environ.pop("FLUX_MARI_SCRIPTS_DIR", None)
            self.assertEqual(autostart._scripts_dir(), Path("E:/studio/mari"))

    def test_install_writes_every_folder_mari_may_read(self):
        # 2026-09-25: bridge installed, Mari open, still orange. One copy in the
        # OneDrive Documents (or the first MARI_SCRIPT_PATH entry) is not always read.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            env = {"MARI_SCRIPT_PATH": str(tmp / "studio")}
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(autostart, "_documents_dir", return_value=tmp / "OneDrive" / "Documents"), \
                    mock.patch.object(Path, "home", return_value=tmp / "home"):
                os.environ.pop("FLUX_MARI_SCRIPTS_DIR", None)
                res = autostart.install()
                self.assertTrue(res["success"], res)
                for d in (tmp / "studio", tmp / "OneDrive" / "Documents" / "Mari" / "Scripts",
                          tmp / "home" / "Documents" / "Mari" / "Scripts", tmp / "home" / "Mari" / "Scripts"):
                    self.assertTrue((d / "flux_mari_bridge.py").is_file(), d)
                self.assertTrue(autostart.is_installed())
                self.assertIn("Bridge installe dans", autostart.diagnose())
                self.assertTrue(autostart.uninstall()["success"])
                self.assertFalse(autostart.is_installed())

    def test_existing_init_py_gets_a_flux_block(self):
        # 2026-09-30: with an init.py in the folder Mari 7 runs only that file.
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp) / "s"
            scripts.mkdir()
            init = scripts / "init.py"
            init.write_text("import mari\nprint('tablet')\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"FLUX_MARI_SCRIPTS_DIR": str(scripts)}):
                self.assertFalse(autostart.is_installed())
                (scripts / "flux_mari_bridge.py").write_text("# old copy", encoding="utf-8")
                self.assertFalse(autostart.is_installed())   # copy without block: reinstall
                self.assertTrue(autostart.install()["success"])
                self.assertTrue(autostart.install()["success"])   # idempotent
                text = init.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("import mari\nprint('tablet')\n"))
                self.assertEqual(text.count(autostart._BLOCK_BEGIN), 1)
                self.assertIn("flux_mari_bridge.py", text)
                compile(text, "init.py", "exec")
                self.assertTrue(autostart.is_installed())
                self.assertTrue(autostart.uninstall()["success"])
                self.assertEqual(init.read_text(encoding="utf-8"), "import mari\nprint('tablet')\n")

    def test_no_init_py_is_never_created(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"FLUX_MARI_SCRIPTS_DIR": str(Path(tmp) / "s")}):
            self.assertTrue(autostart.install()["success"])
            self.assertFalse((Path(tmp) / "s" / "init.py").exists())
            self.assertTrue(autostart.is_installed())

    def test_diagnose_quotes_the_bridge_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            logf = Path(tmp) / "flux_mari_bridge.log"
            logf.write_text("a\nMari bridge bind failed on 127.0.0.1:7070: in use\n")
            with mock.patch.object(autostart, "_BRIDGE_LOG", logf), \
                    mock.patch.dict(os.environ, {"FLUX_MARI_SCRIPTS_DIR": str(Path(tmp) / "s")}):
                self.assertIn("bind failed", autostart.diagnose())


class PainterPluginsDir(unittest.TestCase):
    def test_follows_redirected_documents(self):
        from dcc.substance_painter import autostart as sp
        os.environ.pop("FLUX_SP_PLUGINS_DIR", None)
        with mock.patch.object(sp, "documents_dir", return_value=Path("D:/Docs")):
            self.assertEqual(
                sp._plugins_dir(),
                Path("D:/Docs/Adobe/Adobe Substance 3D Painter/python/startup"),
            )

    def test_install_moves_old_plugins_copy_to_startup(self):
        # python/plugins only runs once ticked in Painter: the bridge now lives in startup.
        import tempfile

        from dcc.substance_painter import autostart as sp
        os.environ.pop("FLUX_SP_PLUGINS_DIR", None)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(sp, "documents_dir", return_value=Path(d)):
            old = Path(d, "Adobe", "Adobe Substance 3D Painter", "python", "plugins", sp._PLUGIN_NAME)
            old.parent.mkdir(parents=True)
            old.write_text("# old", encoding="utf-8")
            self.assertTrue(sp.install()["success"])
            self.assertTrue(sp.is_installed())
            self.assertEqual(sp.get_startup_file().parent.name, "startup")
            self.assertFalse(old.exists())


if __name__ == "__main__":
    unittest.main()


class MariBusy(unittest.TestCase):
    """2026-09-26: Mari freezes during a big export; FLUX said "ne repond pas" and gave
    up after 120 s while Mari was still writing."""

    def test_an_export_marks_mari_busy_and_waits_long(self):
        from dcc.mari import client

        seen = {}

        def fake_send(payload, timeout=120.0):
            seen["timeout"] = timeout
            seen["ping"] = client.mari_client.ping()
            seen["info"] = client.mari_client.info()
            return {"ok": True, "files": []}

        with mock.patch.object(client, "_send", side_effect=fake_send):
            client.mari_client.export("/tmp/x", "auto")
        self.assertGreaterEqual(seen["timeout"], 3600)
        self.assertTrue(seen["ping"]["ok"] and seen["ping"]["busy"])
        self.assertFalse(seen["info"]["ok"])
        self.assertIsNone(client._busy_since)

    def test_a_stuck_export_is_given_up_with_where_it_stopped(self):
        """2026-09-26: "Mari charge a l'infini" - FLUX stops waiting when Mari makes no progress."""
        import tempfile
        import threading
        import time
        from pathlib import Path

        from dcc.mari import client

        release = threading.Event()

        def stuck_send(payload, timeout=120.0):
            release.wait(5)
            return {"ok": True, "files": []}

        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(client, "_send", side_effect=stuck_send), \
                mock.patch.object(client, "STALL_S", 0.3), mock.patch.object(client, "_POLL_S", 0.05), \
                mock.patch.object(client, "_log_path", return_value=Path(d) / "bridge.log"):
            (Path(d) / "bridge.log").write_text(
                time.strftime("%Y-%m-%d %H:%M:%S ") + "Mari channel start BCOL (tif, 8 bits, 12 tuiles)\n")
            t0 = time.monotonic()
            res = client.mari_client.export(d, "auto", ["BCOL"])
            release.set()
        self.assertFalse(res["ok"])
        self.assertIn("BCOL", res["error"])
        self.assertLess(time.monotonic() - t0, 4)
        self.assertIsNone(client._busy_since)

    def test_no_mari_call_starts_inside_another(self):
        """2026-09-26: Mari crashed during exports. Mari pumps Qt events while it
        writes, so the bridge timer fires inside an export: the next job must wait."""
        import threading

        from dcc.mari import mari_bridge as b
        order = []

        def export():
            order.append("export start")
            b._drain()          # the timer firing while Mari writes
            order.append("export end")
            return {}

        def info():
            order.append("info")
            return {}

        abandoned = {"abandoned": True}
        for fn, box in ((export, {}), (info, {}), (info, abandoned)):
            b._jobs.put((fn, box, threading.Event()))
        b._drain()
        self.assertEqual(order, ["export start", "export end", "info"])

    def test_a_package_named_mari_is_not_mari(self):
        """2026-11-04: run_tests.py made `import mari` find backend/tests/mari, the
        bridge bound the real port 7070 and FLUX showed Mari open while it was closed."""
        import importlib
        import sys
        import types

        fake = types.ModuleType("mari")   # no Mari API, like the tests package
        with mock.patch.dict(sys.modules, {"mari": fake}):
            sys.modules.pop("dcc.mari.mari_bridge", None)
            with mock.patch("socket.socket.bind", side_effect=AssertionError("bridge bound a port")):
                b = importlib.import_module("dcc.mari.mari_bridge")
            self.assertFalse(b._MARI_AVAILABLE)
            self.assertIsNone(b._server_sock)
        sys.modules.pop("dcc.mari.mari_bridge", None)

    def test_same_named_channels_get_their_own_id(self):
        from types import SimpleNamespace

        from dcc.mari import mari_bridge as b
        chs = [SimpleNamespace(name=lambda n=n: n) for n in ("AO", "AO", "AO")]
        self.assertEqual([i for i, _ in b._channel_ids(chs)], ["AO", "AO (2)", "AO (3)"])

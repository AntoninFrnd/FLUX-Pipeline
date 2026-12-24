"""Houdini: the shelf installs the FLUX HDAs too (non-blocking), HDAs built live one by one, installed where the
open Houdini reads, staged copy while it is closed, missing types built when it connects."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_shelves.core.hda_builds import HDA_BUILDS
from flux_shelves.infrastructure.hda_files import purge_hda_backups
from flux_shelves.infrastructure.user_dirs import UserDirs
from flux_shelves.services.houdini_hdas import HoudiniHdas
from flux_shelves.services.houdini_shelf import HoudiniShelf


class FakeHoudini:
    def __init__(self, connected=True, replies=None, ports=()):
        self.connected = connected
        self.replies = list(replies or [])
        self.ports = list(ports)
        self.sent = []

    def is_connected(self):
        return self.connected

    def run(self, code, timeout):
        self.sent.append(code)
        return self.replies.pop(0) if self.replies else {"ok": False, "error": "no reply"}

    def open_ports(self):
        return self.ports

    def run_on(self, port, code, timeout):
        self.sent.append((port, code))
        return {"ok": True, "result": port == 48885}


def fake_builder(failing=""):
    def build(module, function, output):
        if failing and module == failing:
            return {"ok": False, "error": "boom " + module}
        Path(output).write_text(f"{module}:{function}")
        return {"ok": True}

    return build


class FakeHdas:
    def __init__(self, result=(True, "ok"), error=None):
        self.result, self.error, self.calls = result, error, []

    def install(self, version):
        self.calls.append(version)
        if self.error:
            raise self.error
        return self.result


class _Tmp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dirs = UserDirs(environment={}, documents=self.root / "docs", home=self.root / "home")


class HoudiniShelfTests(_Tmp):
    def setUp(self):
        super().setUp()
        self.source = self.root / "Flux.shelf"
        self.source.write_text("<shelfDocument>__BACKEND__</shelfDocument>")
        self.toolbar = self.root / "docs" / "houdini21.0" / "toolbar"

    def shelf(self, hdas, houdini=None):
        return HoudiniShelf(houdini=houdini or FakeHoudini(), hdas=hdas, dirs=self.dirs, source=self.source)

    def test_install_also_installs_hdas(self):
        hdas = FakeHdas((True, "HDAs installed → otls"))
        ok, message = self.shelf(hdas).install("21.0")
        self.assertEqual(hdas.calls, ["21.0"])
        self.assertTrue(ok)
        installed = (self.toolbar / "Flux.shelf").read_text()
        self.assertEqual(installed, f"<shelfDocument>{self.source.parents[3].as_posix()}</shelfDocument>")
        self.assertIn("HDAs installed", message)

    def test_hda_failure_or_exception_does_not_fail_shelf(self):
        ok, message = self.shelf(FakeHdas((False, "no staged HDA"))).install("21.0")
        self.assertTrue(ok)
        self.assertIn("HDA non installes", message)
        ok, message = self.shelf(FakeHdas(error=RuntimeError("boom"))).install("21.0")
        self.assertTrue(ok)
        self.assertIn("boom", message)

    def test_install_reloads_the_shelf_in_open_houdini_only_where_it_reads(self):
        houdini = FakeHoudini(ports=[48884, 48885])
        _ok, message = self.shelf(FakeHdas(), houdini).install("21.0")
        self.assertIn("shelf rechargee dans Houdini :48885", message)
        self.assertEqual([port for port, _ in houdini.sent], [48884, 48885])
        code = houdini.sent[0][1]
        self.assertIn("_FLUX_SHELF = '" + (self.toolbar / "Flux.shelf").as_posix() + "'", code)
        compile(code, "<reload>", "exec")

    def test_remove_keeps_hdas(self):
        hdas = FakeHdas()
        self.shelf(hdas).install("21.0")
        ok, _ = self.shelf(hdas).remove("21.0")
        self.assertTrue(ok)
        self.assertFalse((self.toolbar / "Flux.shelf").exists())
        self.assertFalse(self.shelf(hdas).remove("21.0")[0])


class LiveHdaBuild(_Tmp):
    """2026-09-25: one failed build used to drop EVERY HDA onto its old staged copy and still say "installed"."""

    def setUp(self):
        super().setUp()
        self.otls = self.root / "home" / "houdini22.0" / "otls"
        self.staging = self.root / "staging"

    def hdas(self, houdini, failing=""):
        return HoudiniHdas(houdini=houdini, build_hda=fake_builder(failing), dirs=self.dirs, staging=self.staging)

    def test_every_hda_is_built_staged_and_preferred(self):
        houdini = FakeHoudini(replies=[{"ok": True, "result": []}])
        ok, message = self.hdas(houdini).build_live([self.otls])
        self.assertTrue(ok, message)
        names = {p.name for p in self.otls.glob("*.hda")}
        self.assertEqual(names, {build.filename for build in HDA_BUILDS})
        self.assertEqual({p.name for p in self.staging.glob("*.hda")}, names)
        self.assertTrue({"flux_exporter.hda", "flux_exporter_lop.hda", "flux_exporter_obj.hda"} <= names)
        self.assertIn("_FLUX_EXPECTED", houdini.sent[0])

    def test_one_failure_is_reported_and_others_still_built(self):
        ok, message = self.hdas(FakeHoudini(), "flux_unreal_live_hda").build_live([self.otls])
        self.assertFalse(ok)
        self.assertIn("flux_unreal_live", message)
        self.assertIn("boom", message)
        self.assertFalse((self.otls / "flux_unreal_live.hda").exists())
        self.assertTrue((self.otls / "flux_render_submit.hda").exists())

    def test_old_definitions_are_named(self):
        rows = [
            {"type": "Lop/flux_unreal_live", "ok": True, "others": ["C:/old/otls/flux_unreal_live.hda"]},
            {"type": "Sop/flux_importer", "ok": False, "error": "definition FLUX non chargee", "others": []},
        ]
        _ok, message = self.hdas(FakeHoudini(replies=[{"ok": True, "result": rows}])).build_live([self.otls])
        self.assertIn("C:/old/otls/flux_unreal_live.hda", message)
        self.assertIn("Sop/flux_importer : definition FLUX non chargee", message)

    def test_failed_live_build_is_not_reported_as_installed(self):
        (self.root / "home" / "houdini22.0").mkdir(parents=True)
        reply = {"ok": True, "result": [str(self.root / "home" / "houdini22.0"), "22.0"]}
        ok, message = self.hdas(FakeHoudini(replies=[reply]), "flux_unreal_live_hda").install("22.0")
        self.assertFalse(ok)
        self.assertIn("ancienne version", message)

    def test_open_houdini_gets_one_install_closed_gets_every_dir(self):
        for base in ("home", "docs"):
            (self.root / base / "houdini22.0").mkdir(parents=True)
        docs_otls = self.root / "docs" / "houdini22.0" / "otls"
        reply = {"ok": True, "result": [str(self.root / "docs" / "houdini22.0"), "22.0"]}
        ok, _ = self.hdas(FakeHoudini(replies=[reply])).install("22.0")
        self.assertTrue(ok)
        self.assertTrue((docs_otls / "flux_shot.hda").is_file())
        self.assertFalse((self.otls / "flux_shot.hda").exists())

        ok, message = self.hdas(FakeHoudini(connected=False)).install("22.0")
        self.assertTrue(ok)
        self.assertTrue((self.otls / "flux_shot.hda").is_file())
        self.assertNotIn("prochaine ouverture", message)

    def test_offline_install_with_empty_staging_is_not_a_failure(self):
        (self.root / "home" / "houdini22.0").mkdir(parents=True)
        ok, message = self.hdas(FakeHoudini(connected=False)).install("22.0")
        self.assertTrue(ok)
        self.assertIn("prochaine ouverture de Houdini", message)

    def test_installed_means_every_build_not_just_the_staged_ones(self):
        (self.root / "home" / "houdini22.0").mkdir(parents=True)
        self.otls.mkdir()
        hdas = self.hdas(FakeHoudini())
        for name in ("flux_importer.hda", "flux_exporter.hda"):
            (self.otls / name).write_bytes(b"x")
        self.assertFalse(hdas.is_installed("22.0"))
        for build in HDA_BUILDS:
            (self.otls / build.filename).write_bytes(b"x")
        self.assertTrue(hdas.is_installed("22.0"))

    def test_remove_takes_the_staged_names_out(self):
        (self.root / "home" / "houdini22.0").mkdir(parents=True)
        self.hdas(FakeHoudini(replies=[{"ok": True, "result": []}])).build_live([self.otls])
        ok, message = self.hdas(FakeHoudini()).remove("22.0")
        self.assertTrue(ok, message)
        self.assertEqual(list(self.otls.glob("*.hda")), [])


class HdasBuiltWhenHoudiniOpens(_Tmp):
    """2026-10-13: installed with Houdini closed, the shelf showed but not the HDAs: built when Houdini connects."""

    def test_missing_types_trigger_a_live_build_into_the_read_prefs(self):
        home = self.root / "docs" / "houdini22.0"
        reply = {"ok": True, "result": {"home": str(home), "version": "22.0", "missing": ["flux_unreal_live.hda"]}}
        houdini = FakeHoudini(replies=[reply])
        hdas = HoudiniHdas(houdini=houdini, build_hda=fake_builder(), dirs=self.dirs, staging=self.root / "s")
        result = hdas.ensure_in_session()
        self.assertTrue(result["built"])
        self.assertTrue((home / "otls" / "flux_unreal_live.hda").is_file())
        compile(houdini.sent[0], "<check>", "exec")
        self.assertIn("'flux_work_lop.hda'", houdini.sent[0])

    def test_nothing_built_when_every_type_is_loaded(self):
        reply = {"ok": True, "result": {"home": "C:/h", "version": "22.0", "missing": []}}
        hdas = HoudiniHdas(
            houdini=FakeHoudini(replies=[reply]), build_hda=fake_builder(), dirs=self.dirs, staging=self.root
        )
        self.assertFalse(hdas.ensure_in_session()["built"])


class HdaBackupPurge(unittest.TestCase):
    def test_only_flux_backups_are_removed_and_empty_folder_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            otls = Path(tmp) / "otls"
            backup = otls / "backup"
            backup.mkdir(parents=True)
            for name in ("flux_shot_bak1.hda", "flux_importer_lop_bak12.hda"):
                (backup / name).write_bytes(b"x")
            (backup / "studio_tool_bak1.hda").write_bytes(b"x")
            self.assertEqual(purge_hda_backups([otls, Path(tmp) / "missing"]), 2)
            self.assertEqual([f.name for f in backup.iterdir()], ["studio_tool_bak1.hda"])
            (backup / "studio_tool_bak1.hda").unlink()
            (backup / "flux_shot_bak3.hda").write_bytes(b"x")
            purge_hda_backups([otls])
            self.assertFalse(backup.exists())


if __name__ == "__main__":
    unittest.main()

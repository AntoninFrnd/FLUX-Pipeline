# test_sync.py — Production → Disk sync is create-only and never destructive (ADR 0097 layout).

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from core.tokens_store import load_tokens, save_tokens
from flux_naming.tokens import build_default_tokens
from features.production import api as store
from features.production.api import sync_production_to_disk


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self.proj = Path(tempfile.mkdtemp(prefix="flux_sync_")) / "proj"
        self.proj.mkdir()
        self.addCleanup(shutil.rmtree, self.proj.parent, True)
        save_tokens(self.proj, build_default_tokens())
        self.data = store.default_schema()


class ProductionSyncCreatesFolders(_Base):
    def test_asset_step_task_created(self):
        asset = store.add_asset(self.data, "char", "hero")
        row = store.add_step(asset, "rig", step_tokens=["rig"])
        store.add_known_task(row, "body")

        created = sync_production_to_disk(self.proj, self.data)

        root = self.proj / "assets" / "char" / "hero"
        self.assertTrue((root / "usd").is_dir())
        self.assertTrue((root / "rig" / "body").is_dir())
        self.assertEqual(created["assets"], 1)
        self.assertEqual(load_tokens(self.proj)["name"]["hero"], "char")

    def test_reserved_task_is_not_materialized(self):
        asset = store.add_asset(self.data, "props", "sword")
        row = store.add_step(asset, "geo", step_tokens=["geo"])
        row["known_tasks"] += ["last", "ref"]

        sync_production_to_disk(self.proj, self.data)

        step_dir = self.proj / "assets" / "props" / "sword" / "geo"
        self.assertTrue(step_dir.is_dir())
        self.assertEqual(list(step_dir.iterdir()), [])

    def test_unknown_type_is_not_an_asset_root(self):
        store.add_asset(self.data, "vehicle", "car")
        created = sync_production_to_disk(self.proj, self.data)
        self.assertEqual(created["assets"], 0)
        self.assertFalse((self.proj / "assets" / "vehicle").exists())

    def test_idempotent_second_run_creates_nothing_new(self):
        asset = store.add_asset(self.data, "char", "hero")
        store.add_step(asset, "rig", step_tokens=["rig"])
        sync_production_to_disk(self.proj, self.data)

        created2 = sync_production_to_disk(self.proj, self.data)
        self.assertFalse(any(created2.values()), created2)


class ProductionSyncNeverDestroys(_Base):
    def test_existing_files_are_preserved(self):
        asset = store.add_asset(self.data, "char", "hero")
        store.add_step(asset, "rig", step_tokens=["rig"])
        step_dir = self.proj / "assets" / "char" / "hero" / "rig" / "rigging" / "main" / "last"
        step_dir.mkdir(parents=True)
        precious = step_dir / "proj_char_hero_rig_rigging_main_last.mb"
        precious.write_text("precious bytes")

        sync_production_to_disk(self.proj, self.data)

        self.assertEqual(precious.read_text(), "precious bytes")

    def test_rename_creates_new_leaves_old(self):
        a1 = store.add_asset(self.data, "char", "oldname")
        store.add_step(a1, "rig", step_tokens=["rig"])
        sync_production_to_disk(self.proj, self.data)
        old_root = self.proj / "assets" / "char" / "oldname"
        (old_root / "rig" / "keep.txt").write_text("keep")

        a1["name"] = "newname"
        sync_production_to_disk(self.proj, self.data)

        self.assertTrue((self.proj / "assets" / "char" / "newname" / "rig").is_dir())
        self.assertEqual((old_root / "rig" / "keep.txt").read_text(), "keep")


if __name__ == "__main__":
    unittest.main()

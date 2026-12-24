# Bricks milestone 1, step 1 (ADR 0096): a temp FLUX root with one project, shared by the
# golden route tests. The asset browser read path must answer the same JSON before and
# after the contracts refactor, so the fixture only uses public writers (tokens, USD
# light publish, component, production store), never hand-written internal files.

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from flux_naming import tokens as naming_tokens

# ADR 0097: the project folder name is the project token (lowercase).
PROJECT = "bricks"
# The published file of the fixture: asset char/utah, step geo, task modeling, v001 + live/.
PUBLISHED = {"project": PROJECT, "type": "char", "name": "utah", "step": "geo",
             "task": "modeling", "variant": "main"}
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"
# Set to 1 to rewrite the golden files (only when a response change is intended).
REGEN_ENV = "FLUX_REGEN_GOLDEN"

_USDA = '#usda 1.0\n(\n    defaultPrim = "utah"\n)\n\ndef Xform "utah"\n{\n}\n'


def _production() -> dict:
    return {
        "version": 1,
        "sequences": [{"id": "q_1", "name": "010", "label": ""}],
        "shots": [{"id": "s_1", "seq_id": "q_1", "name": "0010", "label": "",
                   "step_details": {"anim": {"assignee": "ALICE", "status": "WIP"}}}],
        "assets": [{"id": "a_1", "type": "char", "name": "utah", "steps": [
            {"id": "t_1", "name": "model", "order": 0, "step_tokens": ["geo"], "known_tasks": [],
             "origin": "user"},
            {"id": "t_2", "name": "rig", "order": 1, "step_tokens": ["rig"], "known_tasks": [],
             "origin": "user"},
        ]}],
        "asset_groups": [],
    }


class BaselineProject:
    """Temp FLUX root + project; start() patches the root and the metadata backend."""

    def __init__(self, usd: bool = True) -> None:
        # usd=False skips the USD component step (bricks_baseline goldens only).
        self.usd = usd
        self._tmp = tempfile.TemporaryDirectory(prefix="flux_bricks_", ignore_cleanup_errors=True)
        self.root = Path(self._tmp.name).resolve()
        self.project = self.root / "DOSSIER_PROJETS" / PROJECT
        self._patches: list = []

    def start(self) -> None:
        from core import repository_factory as rf
        from features.production import api as production_api

        (self.root / "config").mkdir(parents=True)
        self.project.mkdir(parents=True)
        self._patches = [
            mock.patch("core.paths.get_flux_root", return_value=self.root),
            # Always the JSON backend, whatever this machine's config.json says.
            mock.patch.object(rf, "_repository", rf.JsonFileRepository(rf._locate)),
            mock.patch("core.config.get_last_project", return_value=PROJECT),
        ]
        # One feed per fixture: run_tests.py shares a single feed for the whole run, so
        # the publish events of earlier setUps would leak into the production golden.
        feed = self.root / "config" / "activite.json"
        self._patches.append(mock.patch("core.paths.get_activity_path", return_value=feed))
        for p in self._patches:
            p.start()
        production_api.invalidate_scan_cache()
        self._populate()

    def stop(self) -> None:
        from features.production import api as production_api

        production_api.invalidate_scan_cache()
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _populate(self) -> None:
        from core import tokens_store as tok
        from features.production import api as store
        from core.publish_store import live_pointer as lp
        from flux_naming import layout
        from flux_naming.naming import build_filename, get_base_name

        tokens = naming_tokens.build_default_tokens()
        tokens["name"].update({"utah": "char", "empty": "char"})
        tokens["seq"]["010"] = None
        tokens["shot"][naming_tokens.shot_key("010", "0010")] = {}
        tok.save_tokens(self.project, tokens)
        # One plain-text USD publish (v001 + a LIVE copy), no pxr needed.
        folder = layout.variant_dir(self.project, PUBLISHED)
        base = get_base_name(build_filename(PUBLISHED))
        version = layout.file_path(self.project, PUBLISHED, "usda", version="v001")
        version.parent.mkdir(parents=True)
        version.write_text(_USDA, encoding="utf-8")
        assert lp.write_live(folder, base, ".usda", version, 1, lp.MODE_COPY) is not None
        # The publish event the production page matches to the geo row (publishes_by_step).
        # log_event, not log_publish: no Flows / notify hooks in tests.
        from features.activity.api import log_event
        assert log_event("unknown", "publish", PROJECT, version.name, dest_folder=version.parent)
        if self.usd:
            from tests.usd_assembler._assets import model_text, publish_asset
            publish_asset(self.project, "utah", "geo", model_text("utah"))
        assert store.save_production(PROJECT, _production())

    def client(self) -> TestClient:
        from routers import files, production, usd_assembler

        app = FastAPI()
        # Same prefixes as main.py.
        app.include_router(files.router, prefix="/files")
        app.include_router(usd_assembler.router, prefix="/usd")
        app.include_router(production.router, prefix="/production")
        return TestClient(app)


# Values that change on every run: they are replaced by placeholders, the keys stay.
_VOLATILE_KEYS = {"mtime", "modified", "date", "time", "timestamp", "created", "updated",
                  "production_version", "size"}
# Activity event ids: <yyyymmdd>T<hhmmss>_<user>_<random>.
_EVENT_ID = re.compile(r"^\d{8}T\d{6}_.+_[0-9a-f]+$")


def normalize(data, root: Path):
    """Replace the temp root by <ROOT> (both slash styles) and blank volatile values."""
    roots = {str(root), root.as_posix(), str(root).replace("\\", "\\\\")}

    def walk(v, key=None):
        if isinstance(v, dict):
            return {k: walk(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        if key in _VOLATILE_KEYS and v not in (None, "", 0):
            return "<VOLATILE>"
        if isinstance(v, str):
            if key == "id" and _EVENT_ID.match(v):
                return "<EVENT_ID>"
            for r in sorted(roots, key=len, reverse=True):
                v = v.replace(r, "<ROOT>")
            return v.replace("\\", "/")
        return v

    return walk(data)


def check_golden(test, name: str, data) -> None:
    path = GOLDEN_DIR / f"{name}.json"
    text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if os.environ.get(REGEN_ENV) == "1" or not path.exists():
        GOLDEN_DIR.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        if os.environ.get(REGEN_ENV) != "1":
            test.fail(f"golden file created, review and rerun: {path.name}")
        return
    test.assertEqual(json.loads(path.read_text(encoding="utf-8")), json.loads(text),
                     f"{name}: response changed (golden {path.name})")

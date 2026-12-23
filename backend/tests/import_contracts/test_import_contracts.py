"""Architecture guard: the import-linter contracts of backend/.importlinter must hold.

A broken contract fails run_tests.py, so a module boundary cannot regress silently.
import-linter runs in a child process (its own sys.path, no state leaked into the suite),
from backend/ so the root packages resolve, without cache (nothing written to the repo).
import-linter is a listed requirement (requirements.txt): missing means a failure, not a
skip, otherwise the guard would vanish on a machine that lacks it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

_BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Root packages that live in bricks (src layout), not in backend/: on the child's path.
_BRICK_SOURCES = [
    os.path.join(os.path.dirname(_BACKEND), "bricks", name, "src")
    for name in ("flux_naming", "flux_runtime", "flux_dispatcher", "flux_activity", "flux_launcher", "flux_production",
                 "flux_review", "flux_calendar", "flux_roles", "flux_team", "flux_accounts", "flux_settings",
                 "flux_system", "flux_publisher", "flux_importer", "flux_shelves", "flux_work",
                 "flux_folders", "flux_render", "flux_notify", "flux_usd", "flux_flows")
]
_RUNNER = (
    "import sys\n"
    "from importlinter.cli import lint_imports\n"
    "sys.exit(lint_imports(config_filename='.importlinter', no_cache=True, no_logo=True))\n"
)


class ImportContractsTests(unittest.TestCase):
    def test_config_exists(self) -> None:
        self.assertTrue(os.path.isfile(os.path.join(_BACKEND, ".importlinter")))

    def test_contracts_kept(self) -> None:
        python_path = os.pathsep.join([*_BRICK_SOURCES, os.environ.get("PYTHONPATH", "")])
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=python_path)
        proc = subprocess.run(
            [sys.executable, "-c", _RUNNER],
            cwd=_BACKEND,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        self.assertEqual(
            proc.returncode,
            0,
            "import-linter contracts broken (backend/.importlinter):\n" + proc.stdout + proc.stderr,
        )


if __name__ == "__main__":
    unittest.main()

"""Style gate: every path listed in [tool.flux_style] of the root pyproject.toml passes ruff and pyright.

A rewritten module joins that list (bricks step 7) and must keep passing, so the style cannot regress
silently. Rules and reasons: PRIVATE/docs/architecture/CODE_STYLE.md. A missing tool is a failure, not a
skip, otherwise the gate would vanish on a machine that lacks it (ruff: requirements-dev.txt; pyright:
package.json devDependencies, `npm install`).
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PYPROJECT = REPO_ROOT / "pyproject.toml"
PYRIGHT = REPO_ROOT / "node_modules" / "pyright" / "index.js"
TIMEOUT_SECONDS = 600


def gate_paths() -> list[str]:
    """The paths that already follow the FLUX code style, as listed in the root pyproject.toml."""
    with PYPROJECT.open("rb") as stream:
        config = tomllib.load(stream)
    return list(config["tool"]["flux_style"]["paths"])


def run_tool(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run one checker from the repo root, so it reads the root pyproject.toml."""
    return subprocess.run(
        command,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT_SECONDS,
    )


class StyleGateTests(unittest.TestCase):
    def test_every_listed_path_exists(self) -> None:
        missing = [path for path in gate_paths() if not (REPO_ROOT / path).exists()]
        self.assertEqual(missing, [], "paths listed in [tool.flux_style] that do not exist")

    def test_ruff_lint(self) -> None:
        result = run_tool([sys.executable, "-m", "ruff", "check", "--output-format", "concise", *gate_paths()])
        self.assertEqual(result.returncode, 0, "ruff check failed:\n" + result.stdout + result.stderr)

    def test_ruff_format(self) -> None:
        result = run_tool([sys.executable, "-m", "ruff", "format", "--check", *gate_paths()])
        self.assertEqual(result.returncode, 0, "ruff format would change files:\n" + result.stdout + result.stderr)

    def test_pyright_strict(self) -> None:
        self.assertTrue(PYRIGHT.is_file(), f"pyright missing ({PYRIGHT}): run `npm install` at the repo root")
        result = run_tool(["node", str(PYRIGHT), *gate_paths()])
        self.assertEqual(result.returncode, 0, "pyright strict failed:\n" + result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

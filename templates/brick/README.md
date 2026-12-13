# Brick template

Starting point of a FLUX brick that already passes the style gate (`backend/tests/style`).

1. Copy this folder to `bricks/<name>/`, rename `flux_example` to `flux_<name>` everywhere, and the test files to
   `test_<name>_*.py`. Tests stay flat in `tests/`, one file per module (`test_<name>_<module>.py`): brick test
   modules are top-level next to the backend packages, so a `tests/core/` folder would clash with `backend/core`.
   `run_tests.py` puts `src/` on the path and runs them.
2. Keep only the layers the brick needs: a small brick may have just `core/` and `__init__.py`. No empty folder.
3. Add `bricks/<name>` to `[tool.flux_style] paths` in the root `pyproject.toml`.

Layers, dependencies pointing inward: `core` (pure rules, no I/O) <- `services` (use cases) <- `infrastructure`
(disk, network) and `ui` (CLI, routes). `__init__.py` is the public door: other code imports only what it exports.

The example: the next version folder of a publish directory (`v001`, `v002`...).

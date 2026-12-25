# flux_naming

The FLUX file and token convention (ADR 0097) as a pure lib: how a token value is written, how a file name is built
and parsed, and where a file goes in the project folder. Standard library only, imports nothing from FLUX
(import-linter contract `flux-naming-is-pure`), Python 3.10 compatible because DCC-side scripts import it inside
Maya 2024.

| Module | Holds |
| --- | --- |
| `constants` | slot order, paddings, prefixes, reserved folder names, USD products, default types / steps / tasks |
| `naming` | `format_token`, version labels, `build_*_filename`, `parse_filename`, `parse_published_filename`, `parse_product_filename`, validation |
| `tokens` | shape of a project's `tokens.json` (defaults, `normalize_tokens`, lookups), no I/O |
| `layout` | folder template: entity roots, variant / version / live folders, USD product paths |

Reading and writing `tokens.json` is the host's job (in FLUX: `backend/core/tokens_store.py`).

Tests: `python -m unittest discover -s tests -t tests` with `src` on `PYTHONPATH`.
`backend/core/__init__.py` puts `src/` on the path in dev (and in DCC-side scripts), the frozen backend gets it from
the pathex of `packaging/backend.spec`.

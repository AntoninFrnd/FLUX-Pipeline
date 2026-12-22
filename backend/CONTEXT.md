# CONTEXT - `backend/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

Sidecar FastAPI (`main.py`, port `FLUX_PORT` defaut 8765, 12 routers, middleware jeton S1). Packages : `core/`, `features/`, `flux_core/`, `flux_actions/`, `dcc/`, `routers/`, `utils/`, `resources/`, `tests/`. Flows v2 (publish par flow en v2 depuis P8) est la brique `bricks/flux_flows`, routes comprises (`brick_table.py` les nomme), voir son CONTEXT.md.

Tests : depuis `backend/`, `python tests/run_tests.py` (plusieurs processus, `--jobs N`, `--jobs 1` = un seul ; verdict PASS attendu).

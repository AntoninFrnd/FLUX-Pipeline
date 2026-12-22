# CONTEXT - `backend/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

Sidecar FastAPI (`main.py`, port `FLUX_PORT` defaut 8765, 12 routers, middleware jeton S1). Packages : `core/`, `features/`, `flux_core/`, `flux_actions/`, `dcc/`, `routers/`, `utils/`, `resources/`, `tests/`. Flows v2 (publish par flow en v2 depuis P8) est la brique `bricks/flux_flows`, routes comprises (`brick_table.py` les nomme), voir son CONTEXT.md.

Tests : depuis `backend/`, `python tests/run_tests.py` (plusieurs processus, `--jobs N`, `--jobs 1` = un seul ; verdict PASS attendu).

## Briques installees et briques actives

`brick_table.py` : une ligne par brique (routers, packs de nodes, commande, `required`), lue par `main.py`, `node_packs.py`,
`flux_cli.py`, `packaging/backend.spec`. Une ligne sans `package` = une partie de FLUX, pas une brique. Les briques actives
d'un projet : cle `bricks` de son `pipe.yaml` (`providers/manifest.py`, `docs/development/PIPE_YAML.md`).

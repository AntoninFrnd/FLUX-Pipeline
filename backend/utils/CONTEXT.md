# CONTEXT - `backend/utils/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

`project_utils.py`, `user_utils.py` : helpers projet/utilisateur.

`user_utils.get_enabled_dccs` / `set_enabled_dccs` (V8 U10) : liste `enabled_dccs` dans `User.json` ; absente = toutes les DCC (compat). Cles validees contre `features.launcher.api.DCC_FRONTEND_KEYS`. Routes `GET/PUT /settings/enabled-dccs`.

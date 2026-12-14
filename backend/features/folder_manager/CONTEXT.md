# CONTEXT - `backend/features/folder_manager/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

Creation projet / assets / seq / shots : `project_init.py`, `asset_creator.py`, `seq_shot_creator.py`, nommage par tokens via la lib pure `bricks/flux_naming/` (brique) (`naming.py`, `tokens.py`) et `core/tokens_store.py` (I/O de tokens.json), `preset_manager.py`, `locks.py`, `sequence_template.py` (USD seq/shot), `houdini_render_scene.py` (ADR 0036 / 0037 : scene de rendu de sequence `<SEQ>_render.hip` = template du mainteneur `resources/scenes/houdini/flux_template_sequence_render.hip` + FLUX Sequence + une chaine CRYPTO / RENDER_SETTINGS / FLUX Render / ROP par bloc, au moins 3 blocs, hython isole, jamais ecrasee ; preset livre "Rendu <SEQ>" via `builtin_presets` / `open_builtin_preset`, `GET presets?builtin=1`), `houdini_scene_template.py` (scene lighting).

`project_config.py` (V8 U1, ADR 0006/0011) : `<projet>/_flux_setup/project.json` (ADR 0054 : tous les fichiers FLUX du projet vivent dans `_flux_setup/`, resolus par `core/project_setup.setup_path`, migration a l'ouverture ; `locks.py` verrouille toujours `_flux_setup`) = `project_id` stable, `schema_version`, fps, resolution, `usd` (1.0 / Y), `ocio_config`, `env`, `storage`. Cree par `create_project` et automatiquement a la premiere ouverture (`PUT /project/current`, `GET /folder/projects/{p}/tokens`, `GET /folder/projects/{p}/config`). Creation exclusive `O_EXCL` puis relecture ; auto-heal des cles manquantes sans toucher aux valeurs ; fichier illisible deplace en `project.corrupt-<stamp>.json` ; copies de conflit OneDrive `project-*.json` : le `project_id` au `created_at` le plus ancien gagne (warning, copies jamais supprimees). Fenetre "Parametres avances" a la creation d'un projet (front `ProjectSettingsDialog.tsx`, Enregistrer / Passer) : generee depuis `PROJECT_SCHEMA` renvoye par `GET .../config` (`title` = libelle, `x-flux-hidden` = masque ; une cle de project.json absente du schema s'affiche quand meme, champ deduit de la valeur) ; ecrite par `PUT /folder/projects/{p}/config` -> `write_project_settings` (fusion des cles de premier niveau, identite protegee, refus 400 si schema invalide). Nouvelle option = propriete + `title` dans `PROJECT_SCHEMA` + defaut dans `default_project_config`. Schema JSON en ligne, erreurs = warnings (jamais bloquant).

Les cles de `locks.py` sont des chemins absolus (ADR 0004 proposee).

`update_sequence` (appele par la sync Production) : sequence, shots, dossiers de step et de task sur le gabarit
ADR 0097 (`flux_naming/layout.py` : `shots/[{ep}/]{seq}/{shot}/{step}/{task}`, episode optionnel). Avec `counts=`, il ajoute ce qu'il a vraiment cree
(`sequences`, `shots`, `steps`, `tasks`). Create-only.

Tokens (ADR 0097) : `core.tokens_store.load_tokens` lit `tokens.json` (sections `flux_naming/tokens.py` TOKEN_SECTIONS : type, name, step, step_shot, task, task_shot, ep, seq, shot, custom ; valeurs en minuscules, camelCase, `_` interdit) ; absent ou d'une autre convention = defauts (`flux_naming/constants.py`, steps de plan layout, anim, fx, cfx, crowd, light, comp, render). Aucun chemin dans tokens.json : le gabarit est `flux_naming/layout.py`. `GET /folder/projects/{p}/sequences` renvoie aussi `padding` (`{ep, seq, shot}` = `EP_PADDING`, `SEQ_PADDING`, `SHOT_PADDING`) pour que le Publisher numerote comme le backend.

Le nettoyeur d'anciens layouts (`asset_cleanup.py`, ADR 0033) et le clone de projet sont retires avec l'ADR 0097
(pas de migration).

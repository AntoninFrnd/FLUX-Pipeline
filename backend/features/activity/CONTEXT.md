# CONTEXT - `backend/features/activity/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

Fil d'activite, chat, @mentions, notifications perso : le moteur est la brique `bricks/flux_activity` (etape 7 des
briques, 2026-12-14 ; son README liste les couches). Ici ne reste que la porte `api.py` : elle branche le repository
(JSON ou SQLite), `core.paths`, les alias d'accounts, `flux_naming.parse_published_filename` et `core.events`, et garde les noms
de fonctions d'avant. JSONL append-only sous lock inter-process, rotation vers `config/archive/`, etat lu dans un
fichier compagnon `<log>_read.json`. Routes : `routers/activity.py` (ETag via `repository.version_token`).
Un flow sauve qui nomme encore `features.activity.activity_writer:...` (ou un autre ancien module) echoue ;
`python -m flux_actions.migrate_functions <FLUX_ROOT>` reecrit ces references vers la porte.

**Evenements (bus `core/events.py`)** : activity n'importe ni notify ni Flows. `log_publish` emet `PUBLISH_DONE`,
`record_mentions` et les appels du chat emettent `MENTIONS` ; les abonnes sont declares dans `backend/event_wiring.py`
(charge au premier emit du process, backend ou DCC) : Flows `event.on_publish` puis notify. Un abonne qui leve est
loggue, jamais remonte.

**`log_publish` (zone fragile, P5 Flows)** : apres l'ecriture d'activite, emet `PUBLISH_DONE` ; cote Flows
`flux_flows.infrastructure.events.publish_done` donne l'evenement `event.on_publish`. Non bloquant, sans effet sans flow actif
OnPublish, coupe par `FLUX_FLOWS_HOOKS=0` (lu a chaque appel, Parametres avances "Flows apres publish"), une emission
qui leve est loggee sans toucher au publish (`tests/publisher/test_publish_hooks.py`). Commit isole (`git revert` possible).

L'ancienne fiche reste juste pour JSONL/rotation, mais son ETag base sur `stat` est remplace par `version_token`.

Chat par projet (2026-09-27) : `DOSSIER_PROJETS/<projet>/teamChat.json` (`paths.get_project_chat_path`), plus de chat commun. `GET /activity/chat?project=` (sans projet ou projet inconnu : messages vides), `POST /activity/chat {project, message}` (400 nom invalide, 404 projet inconnu). `resolve_chat_path` refuse separateurs et `..`. Les @mentions restent globales par utilisateur et portent un champ `project`. L'ancien `config/teamChat.json` n'est plus lu (pas de migration : impossible de savoir a quel projet appartient chaque message) ; la migration SQLite prend les chats de chaque projet.

Notifications personnelles (retake 04, ADR 0045) : `notifications.py` (fonctions pures) + `GET /activity/notifications?project=&scope=self|global`. Raison par event : shot suivi (cle favori `<projet>|<seq>/<shot>|*`), step favori (`<projet>|<type>/<name>|<step>[|<task>]`), step assigne (`step_details.assignee`). Artiste = utilisateur courant du backend. Tests : `tests/activity/test_notifications.py`.

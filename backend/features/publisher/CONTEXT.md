# CONTEXT - `backend/features/publisher/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

Moteur : brique `bricks/flux_publisher` (bricks step 7, 2026-12-16 : `Publisher` copie / note / journal / hooks, `DestinationPreview`, `PublishNotes`, conform .tx OpenImageIO, CLI `flux publisher conform`). `api.py` est la porte : il branche `core/publish_store` (port `PublishStore`), `log_publish` et `after_usd_publish`. Le stockage est dans `core/publish_store/` : `resolve.py` (`resolve_publish_path`), `publish_layout.py` (ADR 0097 : `vNNN/<base>_vNNN.ext` + `live/<base>_live.ext`), `live_pointer.py` (ADR 0017 : `vNNN` immuable ecrit d'abord, live derive en layer USD / copie + `.flux.json` / `.link`), `DestinationPreview` de la brique (lecture seule : carte Destination du publisher, `GET /publish/destination`), `version_resolver.py`, `modif_log.py`, `flux_publisher.infrastructure.texture_tx` (.tx OpenImageIO ; option "Export .tx seulement" (`tx_only`, fichier local + Painter / Mari / Designer) : `dcc/texture_publish.convert_to_tx` convertit dans un dossier temp puis publie le .tx a la place de l'image, jamais publier puis supprimer (versions comptees par extension)), `usd_proxy.py` (purpose=proxy : meshes decimes, grooms BasisCurves 1 courbe sur N, ADR 0026). Orchestration : `flux_actions/config/publish*.yml`.

Zone a risque (tous les DCC + projets existants). Le layout par sous-dossier de format decrit dans l'ancienne fiche est OBSOLETE.

## Chemin d'un publish (ADR 0097)

* `resolve_publish_path` : `parse_filename` du nom (asset `{project}_{type}_{name}_{step}_{task}_{variant}`, plan `{project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}`) puis gabarit `flux_naming/layout.py` (`.../{step}/{task}/{variant}/`). Les valeurs doivent exister dans `tokens.json` (step / step_shot, name, seq, shot).
* Echec de resolution : `explain_unresolved_publish` donne la raison lisible (task inconnue...), renvoyee par `POST /publish` dans `message` et affichee dans le toast du Publisher.

## live (ADR 0017, U3a)

* `publish_into_layout` : ecrit `<base>_vNNN.ext` (temp + rename, jamais d'ecrasement, NNN+1 si la cible existe), puis derive live.
* Formes : `.usd`/`.usda` pointeur texte, `.usdc` pointeur crate (pxr, sinon copie), autres = copie + `<base>_live.ext.flux.json`, lien = `<base>_live.ext.link` (JSON `{target, version, published_at, user[, pattern]}`).
* Classement : taille > `storage.live_link_threshold_gb` (hors USD) -> link ; sequence / `.vdb` -> link ; `storage.live_mode` du `project.json` (`{".abc": "link"}`) ; USD -> layer ; reste -> copie.
* live verrouille : 3 essais, puis warning ; le `vNNN` reste valide, la fonction retourne le fichier version.
* Ecrivains directs (ROP Houdini + scene `.hip`, Nuke Write/script, Photoshop), U3b : `reserve_version` (premier NNN libre fichier + dossier sequence) -> le DCC ecrit `<base>_vNNN.ext` ou `<base>_vNNN/` -> `finalize_rendered_version` (ou `features.publisher.api.finalize_publish` quand la sortie peut etre de l'USD : memes hooks qu'un publish) derive live (sequence = `.link` avec `pattern`). Echec : `discard_rendered_version`. `archive_flat_live` reste pour compat (plus d'appelant).
* Live bloquee (`core/publish_store/live_lock.py`) : tous les formats et elements de la tache sur une version choisie ; qui, quand, pourquoi sont notes dans
  chaque pointeur (`lock_*`). Un publish ecrit sa version sans bouger live et repond `live_lock` {version, by, reason}.
* Lecteurs : `read_live`, `find_live_file` (suit `.link`), `published_files` (cache `.flux.json` et temporaires), `next_publish_version` (preflight), `live_version_label`.

## Charge reseau (2026-10-22)

* `core/publish_store/copy_limits.py` : la copie source -> `vNNN` (`write_version`) passe par un plafond de copies simultanees par backend (`FLUX_PUBLISH_MAX_PARALLEL`, defaut 10, les suivantes attendent) et un debit max optionnel par copie (`FLUX_PUBLISH_MAX_MBPS`, 0 = off = `shutil.copy2`). Reglables dans Parametres avances. `GET /publish/queue` = actives / en attente (affiche dans le Publisher).
* `vNNN -> live` reste `shutil.copy2` : mesure sur `\\server` (Python 3.14), 200 Mo en 0,2 s, la copie est faite cote serveur (pas d'aller-retour par le PC). Hardlink teste OK mais non retenu (the maintainer : garder la copie).
* Le POST `/publish` tourne dans `core/executors.HEAVY` (pool borne), pas dans l'executor par defaut des feeds.

## Flows apres publish (P5, 2026-10-23)

`copy_publish` (et chaque exporteur direct) appelle `log_publish`
(`features/activity/api.py`, brique `flux_activity`), qui emet `PUBLISH_DONE` sur `core/events.py` (abonne `flux_flows.infrastructure.events.publish_done`, `event_wiring.py`) : les flows actifs `OnPublish` du
poste partent apres le publish (en parallele des hooks USD `after_usd_publish`, qui suivent `log_publish`). Sans flow
actif = rien ; `FLUX_FLOWS_HOOKS=0` coupe ; une emission qui leve ne change pas le publish. Pas d'`event.before_publish` :
"avant publish" = nodes avant le node publish d'un flow `publish_<soft>` (P6 / P8). Depuis P8 (ADR 0070) les routes
`/dcc/<soft>/publish` appellent ces fonctions par le flow quand le projet est en v2 ; `publish_layout.py` n'a pas change. Tests : `tests/publisher/test_publish_hooks.py`.

# CONTEXT - `backend/features/work/`

> Decisions : ADR 0051, ADR 0090 (un travail = une scene), ADR 0103 (Maya et Houdini, assets et shots).

FLUX Work : les versions de travail Maya et Houdini, un dossier par entite, logiciel et step. Le moteur vit dans `bricks/flux_work` (bricks etape 7) ;
`api.py` est la porte : elle branche `work_dir` (tokens + layout `flux_naming`), les templates livres
(`BUNDLED_TEMPLATES`), et l'index pipeline (`features.system`).
`infrastructure/work_store.py` de la brique (fonctions sur disque) :
* `work_dir(project_path, WorkRef)` (porte) : `assets/{type}/{name}/work/{software}/{step}` ou
  `shots/[{ep}/]{seq}/[{shot}/]work/{software}/{step}`. *task* = un step, declare ou libre ; `shot` vide = travail
  de sequence. Le dossier nait a la premiere sauvegarde, ou a la main (`/folder/task-folder`).
* `services/save_open_scene.py` : FLUX demande au logiciel connecte (`dcc/work_sessions.py` : Maya, Houdini ; `dcc/bridge_sessions.py` : les autres) d'enregistrer SA
  scene ouverte sous le numero reserve. Verrou d'un autre, scene venue d'ailleurs, version plus recente : renvoyes en
  `questions`, rien n'est ecrit avant `confirmed`. Une sauvegarde ratee libere sa reservation.
* `services/open_scene.py` : `POST /work/resume` ouvre une COPIE d'une version, nommee comme la suivante (jamais la sauvegarde
  elle-meme) ; `POST /work/start-scene` fait une scene neuve (fps du projet, images du plan, template Houdini) sauvee en w001.
  Etape `lookdev` dans Houdini : la scene montre l'USD assemble de l'asset ou du plan, cadre par une camera et eclaire
  (`dcc/houdini/lookdev_scene.py`), sauf si le projet a son template `lookdev`. Rien n'en est publie.
  Questions avant d'ecrire : `locked`, `unsaved`. Logiciel ferme : `launch_session.py` le demarre sur la copie.
* Versions `wNNN.json` + `wNNN.hip|.hiplc|.hipnc|.ma|.mb` (w000 = template ; extension Houdini selon la licence qui a sauve,
  `hip_ext_for_license`). `reserve_version` prend le numero par creation exclusive (`O_EXCL`, etat `writing`), jamais
  reutilise, et donne le chemin `scene` ; `commit_version` exige la scene sur disque (pas de hash : deux saves identiques
  d'un .hip different, ADR 0090) ; `abort_version` ne retire jamais une version `ok`. Une reservation `writing` de plus
  de 15 min est `stale` (sauvegarde plantee). Le manifeste porte son `WorkRef` (`project`, `task`, `software`, `type`, `name`, `seq`, `shot`).
* `start_work` : scene a ouvrir pour une tache (derniere version `ok`) ; tache vide = template copie en `w000`
  (jamais par-dessus un fichier). Houdini ouvre w000, pose le contexte et sauve `w001` tout de suite.
* `identify(path)` : tache d'une scene ouverte `.../wNNN.<ext>` depuis son manifeste (None = scene libre).
* `lock.json` indicatif : `take_lock` (refus si tenu par un autre, `force` = reprise tracee `taken_from`),
  `release_lock` (seul le detenteur). `task_status` : versions, `latest`, `read_only`, `diverged` (`based_on` != derniere).
* Templates : `template_hip` (projet `template/houdini_work/<step>.hip*` > FLUX `<step>.hip` > FLUX
  `default_sop.hip` / `default_lop.hip` selon `TASK_CATEGORY`). FLUX livre `resources/scenes/houdini/work/`
  (`default_sop.hip`, `default_lop.hip`, noms de nodes en minuscules), construits par `dcc/houdini/work_template_build.py` (hython).

Les manifestes vivent avec les scenes dans le dossier de travail (comme les fichiers publies), pas dans le
MetadataRepository : ils decrivent des octets ecrits par le logiciel (ADR 0005).

`services/backup_cleaner.py` de la brique (ADR 0090 point 8, ADR 0092) : porte `scan_backups` / `delete_backups` des backups Houdini des dossiers FLUX Work
(`backup/`, `*_bak*`, jamais `wNNN`) et des copies d'autosave du projet sur ce poste, plus vieux que `keep_days()`
(reglage `houdini_backup_keep_days`, defaut 14, 0 = coupe), le plus recent de chaque scene garde. `apply` ne supprime que
les ids d'un nouveau scan, journal `.flux_cleanup/houdini_backups/`. Routes dans `routers/folder_manager.py`
(`/folder/projects/{p}/cleanup/houdini-backups`) ; UI : onglet Disque et panneau des Supervisors a 13h / 18h.

Routes : `routers/work.py`, montees sous `/work`. Production : `POST /work/versions` (scenes sauvees d'un step, les deux
logiciels, plus recente d'abord) et `POST /work/save` (scene ouverte -> version suivante, cree aussi `user/<ARTISTE>`).
HDA FLUX Work, sequences et shots seulement (`tasks`, `status`, `reserve`, `commit`, `abort`,
`start`, `identify`, `lock`, `unlock`, `module`, `shots`, `template`). Production importe une version `wNNN` dans la scene
ouverte (`POST /dcc/houdini/import/scene`, `dcc/houdini/scene_import.py`), elle ne l'ouvre jamais. Auteur par defaut = utilisateur courant du backend.
Tests : regles dans `bricks/flux_work/tests/`, porte et routes dans `tests/work/`. CLI : `flux work`.

# CONTEXT - `backend/dcc/houdini/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

`flux_houdini_server.py` (HTTP in-app 48884..48891, refuse les navigateurs S2), `client.py`, `shot_sync.py` (stages de shot regeneres par Production pousses aux Houdini ouverts : `refresh_from_flux` des FLUX Shot), `houdini_export.py` / `houdini_import.py` / `houdini_usd_light_export.py`, `autostart.py` (package `packages/flux.json` + favoris `jump.pref` `$FLUX/` et `$FLUX/DOSSIER_PROJETS/` ajoutes a l'installation, retires a la desinstallation), `hda/` (HDA importer/exporter ; `hda/flux_work_hda.py` = HDA FLUX Work SOP / LOP, une scene `.hip` par travail, ADR 0090 ; `scene_import.py` = import (fusion) d'un `.hip` dans la scene ouverte, FLUX n'ouvre jamais une scene ; `object_import.py` = camera, prop anime ou squelette seul (abc / fbx) importe en objets dans /obj, les autres abc et les fbx skinnes restent un node de geometrie ; `work_template_build.py` = templates `.hip` (hython)), `startup/`.

Ne jamais ecrire dans `houdini.env` (crash Houdini 22). Ne jamais exposer le `usd-core` pip au Python de Houdini.

Import USD "Ouvrir dans Houdini" (2026-09-17) : toujours par contexte (`create_usd_context_import`, sonde pxr `features/importer/usd_probe.py`) : `/stage` = Reference LOP (`/assets/<X>` component ou skeleton, `/sets/<X>` assembly), `/obj` ou SOP = HDA `flux_importer` dont la Source vise le meme fichier (`library_import.importer_source_for_file` : tokens si le publish se resout sur ce fichier, Bibliotheque pour un component / assembly live ou vNNN, sinon chemin libre) ; sans HDA : `kinefx::usdcharacterimport` si skeleton, sinon `usdimport`. Tokens : un USD en couches `<base>_vNNN/<base>.usd` est liste et resolu par iteration. Export SOP `.usd*` = `usdexport` (plage = un fichier anime), jamais `rop_geometry`.

Import LOP Reference / Payload / Sublayer (2026-09-24) : `import_into_lop` + `POST /dcc/houdini/import/lop` (menu "Houdini LOP : Reference / Payload / Sublayer" du Folder Manager). Tout format lisible par le USD de Houdini 22 (`LOP_FILE_EXTS` : usd*, abc, bgeo(.sc), geo, obj, fbx, vdb, gltf/glb, ply, stl), charge tel quel par les plugins de format, sans SOP. Node selectionne du meme genre (Reference LOP pour reference et payload, Sublayer LOP) : fichier ajoute en nouvelle entree (ou dans la derniere vide) ; sinon nouveau LOP branche apres la selection (sinon le display), hors reseau LOP -> `/stage`. Payload = Reference LOP `reftypeN = payload`. Prim : `reference_prim_path` pour un USD, `/<nom du fichier>` sinon. "Ouvrir dans Houdini" (mode auto) en contexte LOP : ajoute au Reference / Sublayer selectionne, reference un non-USD (plus de repli dans /obj), un USD sans cette selection garde le flux `flux_importer`. Code valide en hython 22.
Launcher : `PYTHONUSERBASE` retire de l'env (sinon Houdini charge le pxr pip du Python Store).
HDA `flux_importer` (2026-09-17) : parm `source_mode` = Publish (tokens) / Bibliotheque USD (`/dcc/houdini/importer/library`, `library_resolve`) / Chemin libre (`probe?file=`). Bibliotheque (2026-09-19) : `lib_kind` (asset / decor / shot) -> `lib_class` (assets) ou `lib_seq` (shots) -> `lib_item` filtre ; les items du backend portent `kind`, `class`, `seq`, `name` ; `on_lib_filter` garde l'element s'il passe le filtre, `_sync_lib_filters` (au resolve) recale les menus sur `lib_item`. Un USD avec skeleton passe `usd_character` a 1 : sortie 1 = mesh boneCapture (`kinefx::usdcharacterimport`), sorties 2-3 = skeleton repos / anime. Le module Python est servi par le backend (relancer FLUX), le `.hda` (parms, noeuds internes) est rebuild dans `resources/shelves/houdini/` puis recopie par `reconcile_installed_dccs` au demarrage.

Layout d'assembly (2026-09-17) : `houdini_layout.collect_layout(name)` lit les matrices locales des instances `<set>/<type>/<instance>` sur le stage du node LOP selectionne (sinon display node) et les renvoie au backend (`features/usd_assembler/layout_publish.py` ecrit le layer). Rien n'est ecrit par Houdini.

Icone des HDA FLUX (2026-09-19) : section `IconSVG` = `resources/shelves/houdini/flux_hda.svg`, `setIcon("opdef:.?IconSVG")`. Pas de PNG en `IconImage` : Houdini 22 ne le dessine pas.

FLUX Import /stage importe un asset par son fichier component, sans choix par fichier : le node garde le prim, l'affichage (proxy / geo complete) et le chargement de la geo. Un HDA construit avant ce changement montre encore le dossier "Contenu du component", sans effet : reinstaller le HDA.

FLUX Shot pour une scene a plusieurs shots (ADR 0023, briques du template du mainteneur) : `_branch_end` suit la branche du shot (s'arrete avant un merge ou un ROP) pour le light rig du shot.

2026-09-27 (ADR 0037) : FLUX Shot s'affiche "FLUX Shot Import" (type `flux_shot` inchange) ; Section "Assets et variantes" : lignes `[prim, variant set]` dans `var_rows_json`, choix `var_selN`, appliques par le Python LOP interne `apply_variants` (code autonome, sans FLUX).
Evenements des HDA (2026-09-26) : OnCreated / OnLoaded marques Python par `setExtraFileOption("<section>/IsPython", True)` (+ `IsScript`) et appeles par `kwargs['type'].hdaModule()` (`hda_common.FINALIZE`, `flux_importer_hda`). Avant, ils tournaient en HScript et `hou.phm()` etait faux pendant le chargement : aucun node FLUX ne se resolvait a l'ouverture.

Flows P6a (2026-10-23) : `houdini_export.py` et `houdini_import.py` prennent `client=` (session d'un flow, tout objet
avec `run` / `state`) ; sans lui le singleton `houdini_client` (instance choisie dans FLUX), appels internes inchanges
(`_with`). `HoudiniClient.get` / `post` = noms publics de `_get` / `_post` (node `bridge.http_call`). Le serveur
`flux_houdini_server.py` n'est pas modifie : le headless des Flows est un worker `hython` a part
(`bricks/flux_flows/src/flux_flows/bridges/headless.py`). Nodes `hou*` : `bricks/flux_flows/src/flux_flows/nodes/dcc_houdini.py`.

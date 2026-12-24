# CONTEXT - `backend/features/`

> Reecrit court le 2026-09-16 (V7-05). Ancienne fiche detaillee de mai 2026 retiree (lisible au tag `archive/pre-cleanup`).

Metier par domaine : `folder_manager`, `production`, `publisher`, `importer`, `activity`, `launcher`, `shelf_manager`, `usd_assembler`, `usd_export`, `usd`.

Bloc USD = `usd_assembler` + `usd_export` + `usd` (hooks apres publish, proxy). Le reste de FLUX passe par `usd/api.py` seulement ;
le bloc n'importe jamais publisher (contrats `backend/.importlinter`).

`usd/shot_assembly.py` : le plan est assemble en `shots/.../usd/shot_<seq>_<shot>.usda`, sans version, depuis le casting Production
(`usd/_shot_casting.py`) et les departements du shot (`usd/_shot_lines.py`) ; `usd/asset_assembly.py` + `usd/decor_edit.py` :
le decor. Un asset ou un decor n'a plus de version a epingler (un ancien pin de casting donne un warning).
`usd/reassembly.py` rassemble ce qui lit un publish ; `not_followed` dit a l'ecran pourquoi un fichier n'a pas suivi.
`usd_assembler/validate/publish_check.py` (R3) : controle USD de chaque publish, appele en premier par `publisher/usd_publish_hooks.after_usd_publish` (cle `issues`), warn seulement, ligne "controle USD" dans `modif_logs.json`. `usd_assembler/inspect.py` (R4) : ouvert en `LoadNone`, seul le payload de la racine est charge.
`usd/component_file.py` + `usd/asset_component.py` : le component d'un asset est genere, sans version : `usd/asset_<nom>.usda`, son `payload.usda` et un fichier par departement, `geo`, `rig`, `groom`, `mtl` (chemins relatifs vers les `live/` des departements), refait a chaque publish USD d'un departement et apres un lock / unlock du live. Pas de recette, rien a creer a la main. `component_state` dit les versions lues et ce qui attend. Un decor ou un shot vise ce fichier : un asset n'a plus de version a epingler.

Metadonnees via `core.repository_factory.get_repository()`, octets via filesystem / `get_storage()`.

`review/api.py` (ADR 0047), porte de la brique `bricks/flux_review` : client du protocole de l'API externe de Keyframe Pro (port 18181,
entete 10 caracteres + JSON), projet = une timeline dans l'ordre + autres videos du dossier ; repli
ligne de commande (premiere video) en mode Demo. `flux_production/services/ref_media.py` : chaque depot `/ref` est
journalise dans `ref/modif_logs.json` (versions, auteur), `versions()` et `shot_previews()` (zone `/ref` d'abord, sinon dernier publish image/video `live/*_live.ext` du dossier de la task ou d'une variante, `source: publish`). `flux_production/services/montage.py` : export du montage
de la Timeline (medias + `.otio` + `.edl`, `.mov` H.264 par ffmpeg externe, ADR 0053).
Racine d'un step / d'une task (`resolve_ref_root`, ADR 0097) : `{entite}/{step}[/{task}]/ref` sur le gabarit
`flux_naming/layout.py` (asset `assets/{type}/{name}`, plan `shots/[{ep}/]{seq}/{shot}`).
`flux_production/services/disk_sync.py` (Production -> disque, create-only) : le resume renvoye/loggue compte ce qui est
vraiment cree (`assets`, `sequences`, `shots`, `tasks`, `subtasks`, 0 partout si rien) ; le token
d'une tache de plan = `type_tokens[0]` s'il est connu des maps, sinon `name`.

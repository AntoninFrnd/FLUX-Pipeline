# CONTEXT - `backend/features/launcher/`

Le moteur est la brique `bricks/flux_launcher` (bricks step 7, 2026-12-14, voir son README) : detection des exe, lancement
detache avec environnement nettoye, installation de tous les bridges. N'importe que `flux_runtime` (contrat
`flux-launcher-imports-only-runtime`), CLI `flux-launcher installed | candidates KEY | launch KEY [--scene FILE]`.

`api.py` est la porte (seul module importe ailleurs, contrat `launcher-door`) : memes noms qu'avant la brique. Elle
branche ce que seul FLUX connait, a chaque appel : les chemins d'exe choisis dans la config utilisateur (`core.config`
`dcc_paths`), les scripts `resources/startup` et la plage `DEFAULT_FRAME_START`-`DEFAULT_FRAME_END`, le projet hote
Unreal (`dcc.api`, ADR 0052). Les tests patchent `core.config` ou `api.start_detached`, jamais un module de la brique.

Detection (retake F2, 2026-10-09) : `list_dcc_candidates(key)` = toutes les installs, la meilleure d'abord. Sources :
`FLUX_<DCC>_EXE` (alors seul candidat, jamais enregistre), registre Windows (Maya, Photoshop), liste du launcher Epic
(Unreal), puis les globs de la brique (`core/install_patterns.py`) sur toutes les racines Program Files. Tri : groupe de
priorite, puis version du dossier. Un chemin choisi qui n'existe plus est ignore avec un warning (une fois).
`find_next_to(key, programme)` : hython / mayapy a cote de l'exe, utilise par les Flows headless et la scene Houdini
generee. Meme ordre que le lancement : version du projet, exe choisi, puis la plus recente.

Version par projet : `launch_dcc` lit `software_versions` du project.json du projet actif (`{cle: version}`, reglages du
projet). Absente du poste : `VersionNotInstalledError`, rien n'est lance, les routes repondent `missing_version` et
`installed`. `find_next_to` et `resolve_exe` (sbscooker) suivent la meme version et levent la meme erreur. Une install
sans version dans son dossier (Painter, Designer, Marvelous) prend celle des proprietes de l'exe. Sans choix : exe de la
config, puis la plus recente. La detection se refait a chaque demande, rien n'est enregistre sauf un exe choisi a la main.

Lancement : `start "" "<exe>" ...` (cmd, chaque argument cite et verifie, S4) pour que fermer FLUX ne tue pas le DCC.
Un Maya / Houdini lance sans scene demarre sur 1001-1050 (script en ligne de commande + `FLUX_FRAME_START/END`, rien a
installer dans les prefs) ; script absent -> lancement normal + warning. `launch_exe(exe, scene, label=)` lance l'exe
d'une extension (Flows P6c). `install_all_bridges` (retake F1) : route `POST /dcc/bridges/install-all`, resultat par DCC
`ok` / `skip` / `error`, jamais d'exception.

Tests : moteur `bricks/flux_launcher/tests`, porte `tests/launcher_exe/test_launcher_door.py`, route
`tests/dcc_router/test_install_all_bridges.py`, Unreal `tests/unreal/test_unreal_bridge.py`.

# Build et dev - FLUX

> Repris d'une ancienne note de build et corrige le 2026-09-16 (cible NSIS, sortie `out/installers/`,
> jeton API S1, installeur Python supprime). Les chemins sensibles au build sont listes dans `docs/development/STRUCTURE.md`.

## Installer un poste de dev

* Double-clic `INSTALL_DEV.bat` : `pip install -r backend/requirements-dev.txt` (backend + `httpx2` des tests +
  PyInstaller) puis `npm ci`, puis verifie les imports et `tsc`. Il installe dans le `python` du PATH (celui que lance
  `FLUX_DEV.bat`) mais **ignore le Python d'un logiciel** (Nuke, Houdini, Maya...), les raccourcis du Store et tout
  Python sans pip (le venv d'un autre outil) : il prend alors le Python suivant (`py -3.13`, `py -3`) et previent
  qu'il faut le mettre en premier dans le PATH.
  Les parties Python et Node sont independantes : si pip echoue, `npm ci` tourne quand meme, et le resume final dit
  quelle partie a echoue (code de sortie 1).
  Il n'installe ni Python ni Node : il donne la commande `winget` s'ils manquent.

## Lancer en dev

* Double-clic `FLUX_DEV.bat` (fait `npm install` la premiere fois, puis `npm run dev`).
* `npm run dev` = `tsc -p tsconfig.electron.json` puis Vite (5173) + Electron. Electron spawn `python backend/main.py`
  (Python du PATH, 3.13 chez the maintainer) ; si un backend tourne deja sur `127.0.0.1:8765`, il est reutilise.
* Backend seul : `npm run dev:backend` (= `python backend/main.py`). Attention : un backend lance a la main garde
  l'ancien code tant qu'il n'est pas tue.

## Lancer un build

### Prerequis

* Node.js + npm. Dependances de preference via `npm ci` (strictement `package-lock.json`). `BUILD_INSTALLER.bat`
  fait `npm install` seulement si `node_modules/` manque.
* Python + dependances `backend/requirements.txt` + PyInstaller **dans le meme interpreteur** : le script utilise
  `python -m PyInstaller` (voir erreur "backend sans uvicorn" plus bas).

### Commande

* Double-clic `BUILD_INSTALLER.bat`, ou :

```powershell
$env:CSC_IDENTITY_AUTO_DISCOVERY = "false"
npm run build
```

Sortie : `out/installers/FLUX-Setup-<version>.exe` (installeur NSIS assiste, par utilisateur, sans admin).

Diffusion a l'equipe : copier ce setup dans `<FLUX_ROOT>/FLUX_UPDATE/` (sans le renommer). Au lancement suivant, chaque FLUX installe plus ancien propose la mise a jour (`app/electron/updater.ts`).

### Version (x.x.xxx)

`npm run build` lance `packaging/build.cjs`, qui incremente la version avant de builder :

* chaque build : dernier nombre +1 (`0.1.011` -> `0.1.012`) ;
* question "Incrementer une version mineure ?" (Entree = N) : `x.mineure+1.000` ;
* question "Incrementer une version majeure ?" (Entree = N) : `majeure+1.0.000` (prioritaire sur mineure).

Flags sans question : `node packaging/build.cjs --minor | --major | --no-prompt`.
Source de verite : `package.json` `fluxVersion` (affichage). `version` reste un semver valide (`0.1.11`) car
electron-builder refuse les zeros en tete. Le script reecrit aussi `backend/core/constants.py` `APP_VERSION`
et `packaging/flux_version.nsh` (inclus par `installer.nsh`, cle registre `FluxVersion`). Si le build echoue,
ces fichiers sont remis a la version precedente. Committer ces 3 fichiers apres un build publie.

Lecture de la version :

* App : `app/electron/version.ts` lit `fluxVersion` dans le `package.json` embarque (fallback `app.getVersion()`
  normalise) ; IPC `app:getVersion` renvoie `x.x.xxx`, affiche en bas a droite (`StatusBar`) et dans Parametres.
  L'updater (`FLUX_UPDATE`) compare en numerique (`0.8.001` > `0.8.000`, `0.8.1` == `0.8.001`).
* Installeur : `flux_version.nsh` definit `FLUX_VERSION` (affichage) et `FLUX_SEMVER`. `installer.nsh` refuse de
  compiler si `FLUX_SEMVER` != `${VERSION}` (nsh perime), compare `DisplayVersion` (semver) a `${VERSION}` avec
  `VersionCompare` (meme version / mise a jour / retour arriere) et n'affiche que des libelles `x.x.xxx`.
  Consequence : `npx electron-builder` seul echoue si `package.json` a change sans `build.cjs`.
* Tests : `node --test packaging/build_version.test.cjs` et `backend/tests/system/test_app_version.py`
  (sync `package.json` / `APP_VERSION` / `flux_version.nsh`).

### Etapes individuelles (debug)

```powershell
npm run build:frontend   # Vite -> out/web/
npm run build:backend    # python -m PyInstaller packaging/backend.spec --distpath out/backend --workpath out/backend/build -> out/backend/flux_backend/
npm run build:electron   # tsc -> out/electron/
npx electron-builder --config packaging/electron-builder.yml         # -> out/installers/ (sans bump de version, nom en semver)
npx electron-builder --config packaging/electron-builder.yml --dir   # binaire sans installeur -> out/installers/win-unpacked/FLUX.exe
```

## Ce que fait chaque etape

### 1. `build:frontend` (Vite)

Compile `app/src/` en bundle statique `out/web/`. `base: './'` dans `vite.config.ts` est critique : Electron charge
`index.html` en `file://`. Vite vide `out/web/` a chaque build : le backend doit sortir dans `out/backend/`.

### 2. `build:backend` (PyInstaller, onedir, sans UPX)

`packaging/backend.spec` : entree `backend/main.py`, `datas=[("resources", "resources")]`, `collect_submodules`
uvicorn/fastapi/pydantic (imports dynamiques), `collect_all("pxr")` (usd-core importe en lazy), exclut PySide6/PyQt5/tkinter.
`collect_submodules("flux_flows.nodes")` / `features.dispatcher` : le spec met `backend/` puis les briques (`import core`) dans `sys.path` avant
(sinon liste vide sans erreur, exe sans aucun node Flows : `ModuleNotFoundError flux_flows.nodes.event`, HTTP 500
sur `/flows/catalog`). Le build s'arrete si ces listes sont vides.
`app_datas` liste les fichiers non Python lus a cote du code (`Path(__file__)`) : YAML `flux_actions/config/*.yml`,
`schema.json` des recettes USD, sources des plugins DCC copies dans les logiciels. Tout nouveau fichier de ce type
doit y etre ajoute (sinon FileNotFoundError -> HTTP 500 en build seulement ; test `tests/system/test_frozen_bundle.py`).
En mode frozen, `features/shelf_manager/api.py` retrouve `resources/` via `sys._MEIPASS` ; `config.json` vit dans `%APPDATA%/FluxPipeline/`.

### 3. `build:electron` (tsc)

`app/electron/*.ts` -> `out/electron/` (`main.js`, `preload.js`, `python_bridge.js`).

### 4. `electron-builder`

| Source | Destination |
|---|---|
| `out/web/**`, `out/electron/**`, `packaging/icon.ico`, `packaging/icon.png` | `resources/app.asar` |
| `out/backend/flux_backend/**` | `resources/backend/` (`extraResources`) |

Cible `nsis` x64, `oneClick: false`, `perMachine: false`, hooks `packaging/installer.nsh` (detection MAJ vs installation neuve).

Desinstallation : `Uninstall FLUX.exe` (pose par NSIS a cote de `FLUX.exe`, aussi lance par Reglages > Desinstaller FLUX,
phrase `Understand`). Hook `customUnInstall` de `installer.nsh`, saute pendant une MAJ : tue
`flux_backend.exe`, lance `flux_backend.exe --uninstall-cleanup` (`bricks/flux_system`, `services/uninstaller.py` : blocs FLUX
dans 123.py / 456.py / pythonrc.py / userSetup.py / init.py, fichier supprime s'il ne contenait que FLUX, bridges,
plugins, HDA `flux_*`, shelves, package `flux.json`, entree PYTHONPATH ZBrush, UI ZBrush, presets Painter non modifies,
temp `flux_*`), puis supprime `%APPDATA%\FLUX`, `%APPDATA%\FluxPipeline`, `%LOCALAPPDATA%\FLUX`. Jamais touches : Python
et ses paquets, les logiciels, les projets / FLUX_ROOT, le code perso des scripts de demarrage.

## Specificites

* `signAndEditExecutable: false` : sans Developer Mode, l'extraction de `winCodeSign` echoue (symlinks). Pour une release signee : certificat + retirer la ligne.
* `CSC_IDENTITY_AUTO_DISCOVERY=false` : evite la recherche de certificat dans le store Windows.
* Toutes les deps UI sont en `devDependencies` : Vite les bundle ; sinon electron-builder embarquerait `node_modules/`.
* En prod, `python_bridge.ts` spawn `process.resourcesPath/backend/flux_backend.exe` avec `FLUX_PORT=8765`, puis lit le
  jeton API sur `GET /auth/token` (S1) et le passe au renderer.
* `resources/backend/` contient aussi `flux.exe` (console, `backend/flux_cli.py`) sur le meme `_internal` : la ligne
  de commande, une sous-commande par brique, ex. `flux flows run <flow> [--project P] [--dry] [--set cle=valeur]`
  (version active du flow, comme le bouton Run ; code de sortie 0 ok, 1 run en echec, 2 non lance).

## Retour arriere du publish

Un publish qui casse apres P8 (projet en v2, publish par les flows) : procedure dans
[PUBLISH_ROLLBACK.md](PUBLISH_ROLLBACK.md) (repasser le projet en v1, bridges, `FLUX_LEGACY_PUBLISH`, revert par
logiciel, installeur d'avant P8). Garder l'installeur actuel de cote avant un build qui change le publish.

## Erreurs connues

### Backend packagé qui ne demarre pas (`ModuleNotFoundError: uvicorn`), pris pour un blocage antivirus

**Cause :** PyInstaller lance depuis un autre Python que celui qui a les dependances. **Fix :** `build:backend` utilise
`python -m PyInstaller` ; verifier `python -c "import uvicorn, fastapi"` avec le meme `python`.

### `Cannot find module '@tootallnate/once'`

**Cause :** residu d'une ancienne version d'electron-builder dans `node_modules/`. **Fix :**

```powershell
Remove-Item -Recurse -Force node_modules
npm ci
```

### UI visible mais pages vides, aucune requete

**Cause historique :** `BrowserRouter` avec `loadFile()` (pathname = chemin disque). **Deja corrige :** `HashRouter` (`app/src/App.tsx`).

### UI visible mais backend injoignable

* CORS : en `file://`, Chromium envoie `Origin: null`. `main.py` autorise `"null"` (garde-fou : le jeton S1 est exige sur toutes les routes).
* Jeton : si le renderer n'a pas le jeton (backend relance avec un nouveau jeton), les requetes sont refusees ; `python_bridge.ts` le relit a chaque transition.
* Debug : `Ctrl+Shift+I` (DevTools). Logs Python : `%APPDATA%\Flux\logs\flux_YYYY-MM-DD.log`.

### `Access is denied` sur `app.asar`

**Cause :** Windows Defender/antivirus scanne `app.asar` pendant qu'electron-builder le supprime. L'ancienne parade
(sortie dans `C:/Temp/flux-release`) n'est plus en place : la sortie est `out/installers/` dans le repo. **Fix :** fermer
toute instance de `FLUX.exe`, relancer ; sinon exclusion antivirus sur `out/installers/`.

```powershell
Stop-Process -Name FLUX -Force -ErrorAction SilentlyContinue
```

### Icone Electron par defaut une fois build

**Cause :** le whitelist `files` excluait le dossier des icones (`scripts/` a l'epoque, `packaging/` aujourd'hui), or `main.ts` lit l'icone runtime dans `packaging/icon.*`.
**Corrige :** `packaging/icon.ico` et `packaging/icon.png` sont dans `files`.

**Suite (2026-09-26) :** `FLUX.exe` lui-meme gardait l'icone Electron (raccourci bureau, barre des taches,
Explorateur) : `win.signAndEditExecutable: false` desactive rcedit (il vient du telechargement winCodeSign, en
echec sans certificat). Hook `afterPack: packaging/set_exe_icon.cjs` : remplace le groupe d'icones de l'exe par
`packaging/icon.ico` avec `resedit` (MIT, JS pur, deja dependance d'electron-builder). Log de build :
`[FLUX] exe icon set`. Windows peut garder l'ancienne icone en cache sur un raccourci existant : le recreer.

### Au demarrage, le backend ne se lance pas tant que l'antivirus (Avast) n'a pas valide

**Cause :** `flux_backend.exe` non signe, quarantaine breve au premier lancement. **Corrige cote logiciel :**
`python_bridge.ts` retente le spawn (4 fois, backoff 2 s) puis affiche un message clair. Seule vraie solution :
signer le code, ou exclusion antivirus du dossier d'installation.

### Historique (cible MSI/WiX abandonnee)

`LGHT0094 Icon:FLUXIcon.exe` concernait l'ancienne cible MSI (WiX). La cible est NSIS depuis : ne plus en tenir compte.

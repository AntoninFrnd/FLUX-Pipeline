# Produire sans FLUX

Ce dossier suffit pour lire, publier, assembler et rendre les fichiers du projet avec Maya, Houdini et USD seuls.
FLUX l'écrit et le met à jour ; tu peux copier le projet ailleurs, le dossier vient avec.

Tout se lance depuis `_pipeline/scripts/`, avec un Python 3.11 ou plus récent qui connaît USD : `hython`, `mayapy`,
ou un Python normal après `pip install usd-core`. Dans les exemples, remplace `python` par le tien.

## 1. Où sont les fichiers

```
assets/<type>/<nom>/usd/asset_<nom>.usda           l'asset assemblé, à référencer
assets/set/<nom>/usd/set_<nom>.usda                le décor assemblé
shots/<seq>/<shot>/usd/shot_<seq>_<shot>.usda      le plan assemblé, à ouvrir
.../<étape>/<tâche>/main/v001/                     une version publiée, jamais modifiée
.../<étape>/<tâche>/main/live/                     la version utilisée par tout le monde
```

- Les étapes d'un asset : `geo` (model), `rig`, `shading` (look), `groom`.
- `live/` d'un USD est un petit fichier texte qui pointe sur une version : ouvre-le, tu lis laquelle.
- `live/` d'un gros fichier ou d'une suite d'images est un `.link`, un texte dont `target` dit où aller.
- Les fichiers assemblés lisent `live/` : une nouvelle version publiée se voit sans rien réassembler.

## 2. Ouvrir

- **Houdini** : LOP *Reference* ou *Sublayer* sur le fichier assemblé.
- Les nodes *FLUX Import* et *FLUX Shot* marchent sans FLUX : ils lisent les dossiers du projet. Avant de lancer
  Houdini : `set HOUDINI_PACKAGE_DIR=<projet>\_pipeline\houdini`, puis sauve ta scène dans le projet.
- **Maya** : *mayaUsd*, *Create > Universal Scene Description > Stage from file*.
- Une scène Houdini figée sur ses versions demande le résolveur USD. Avant de lancer Houdini 22 :
  `set HOUDINI_PACKAGE_DIR=<projet>\_pipeline\houdini;<projet>\_pipeline\usd\houdini22.0`. Sans lui, la scène
  s'ouvre sur `live/`.

## 3. Publier

Exporte ton USD où tu veux, puis donne le dossier `main` de la tâche :

```
python publish.py C:/export/hero.usd <projet>/assets/char/hero/geo/modeling/main --department model --prim hero --fps 25
```

- Le fichier est nettoyé et contrôlé comme dans FLUX. Un problème bloquant : rien n'est publié.
- Un avertissement : corrige, ou ajoute `--accept-warnings`.
- Projet en centimètres (l'unité de Maya) : ajoute `--meters-per-unit 0.01`.
- Première version d'une tâche : ajoute `--name`, par exemple `--name demo_char_hero_geo_modeling_main`.
- Animation d'un personnage dans un plan : `--department anim --prim /assets/char/hero01 --element hero01`.
- Lumière, rendu, layout ou tout autre USD d'un plan : `python publish.py FICHIER DOSSIER`, sans `--department`. Rien
  n'est enlevé du fichier. Dans Houdini, pose un *Layer Break* sous l'import : ce qui est au-dessus n'est pas publié.
  Garde l'extension du `live/` que le plan lit déjà (`.usd` ou `.usda`).
- Suite d'images : `python publish.py DOSSIER_DES_IMAGES DOSSIER`, une seule suite par dossier.
- Autre fichier (`.abc`, `.ma`, `.hip`) : `python publish.py FICHIER DOSSIER`, il est copié tel quel.
- Les départements : `model`, `look`, `rig`, `groom`, `anim`, `cfx`, `fx`, `camera`.

## 4. Assembler

Seulement pour un nouvel asset, un nouveau plan, ou un département qui n'avait encore rien publié.
Écris un fichier JSON ; les chemins partent du dossier où il est.

**Un asset**, `hero.json` dans `assets/char/hero/` (`rig`, `groom` et `look` si tu les as) :

```json
{
  "name": "hero",
  "file_stem": "asset_hero",
  "geometry": "geo/modeling/main/live/demo_char_hero_geo_modeling_main_live.usd",
  "look": "shading/lookdev/main/live/demo_char_hero_shading_lookdev_main_live.usd"
}
```

```
python -m flux_usd build-component <projet>/assets/char/hero/hero.json <projet>/assets/char/hero/usd
```

**Un plan**, `shot.json` dans `shots/010/0020/` :

```json
{
  "file_stem": "shot_010_0020",
  "fps": 25,
  "frame_range": [1001, 1050],
  "copies": [
    {"name": "hero01", "asset_type": "char", "file": "../../../assets/char/hero/usd/asset_hero.usda"}
  ],
  "elements": {
    "animation": [
      {"prim": "/assets/char/hero01",
       "file": "anim/blocking/main/live/demo_sq010_sh0020_anim_blocking_main_live_hero01.usd"}
    ]
  },
  "layers": {
    "camera": ["layout/camera/main/live/demo_sq010_sh0020_layout_camera_main_live.usd"],
    "lighting": ["lighting/light/main/live/demo_sq010_sh0020_lighting_light_main_live.usd"]
  }
}
```

- `elements` : un fichier par copie ou par effet (`animation`, `simulation`, `fx`).
- `layers` : un fichier pour tout le plan (`camera`, `layout`, `lighting`, `render`).
- Enlève ce que le plan n'a pas encore, et relance la commande quand il arrive.

```
python -m flux_usd build-shot <projet>/shots/010/0020/shot.json <projet>/shots/010/0020/usd
```

Un décor : `build-assembly`, avec `name`, `file_stem`, `fps` et `copies`.

## 5. Rendre

Un plan que FLUX a monté a déjà ses réglages de rendu : passe directement à `husk`. Pour un nouveau plan, écris
`render.json` à côté de `shot.json`, une fois la caméra dans le plan :

```json
{
  "file_stem": "render_010_0020",
  "shot": "usd/shot_010_0020.usda",
  "output": "render/beauty/main/v001/plan.$F4.exr",
  "levels": [{"settings": {"resolution": [1920, 1080], "samples": 128}}]
}
```

```
python -m flux_usd build-render <projet>/shots/010/0020/render.json <projet>/shots/010/0020/usd/render
```

Ajoute la ligne `"render": ["usd/render/render_010_0020.usda"]` dans `layers` de `shot.json`, puis relance `build-shot`.

Crée ensuite le dossier de sortie, car `husk` refuse de partir s'il n'existe pas :

```
mkdir <sortie>
husk --settings /Render/karma --frame 1001 --frame-count 50 --output <sortie>/plan.$F4.exr <projet>/shots/010/0020/usd/shot_010_0020.usda
```

Sur la ferme, c'est la commande à mettre dans le job Tractor. Rends vers un nouveau dossier `v002/` de
`shots/<seq>/<shot>/render/<tâche>/main/`, puis publie-le sur place, sans copie :

```
python publish.py <main>/v002 <main>
```

Au retour de FLUX, l'onglet *Lancer* de la page Tractor publie aussi les rendus qui attendent.

## 6. En cas de doute

- `python -m flux_usd inspect FICHIER` dit ce qu'un USD contient.
- `python -m flux_usd check FICHIER --department model --prim hero --fps 25` liste ses problèmes.
- Revenir à une version : dans le fichier texte de `live/`, remplace `v003` par `v002` partout.

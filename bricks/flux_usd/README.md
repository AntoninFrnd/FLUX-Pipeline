# flux_usd

Reads, cleans and checks one USD file written by the native export of Maya or Houdini, department by department
(model, look, rig, groom, anim, cfx, fx, camera), then assembles the published files. Imports nothing from FLUX, only `pxr`:
usd-core in the backend, the one of the DCC inside Maya and Houdini. The departments share one code path: what differs is their row in `core/departments.py`.

`services/format/` works on one file. `services/assembly/` puts files together: it writes paths, never a copy of the work.

| Layer | Holds |
| --- | --- |
| `core/departments.py` | the table of the departments: what each keeps, writes, drops and checks |
| `core/component_plan.py` | `ComponentPlan`: the file of each department of one asset |
| `core/assembly_plan.py` | `AssemblyPlan`, `AssetCopy`: the copies of a decor and the layers that place them |
| `core/shot_plan.py` | `ShotPlan`, `Element`, `SHOT_ORDER`: the casting of a shot, and which department wins |
| `core/render_plan.py` | `RenderPlan`, `RenderChanges`, `AOVS`: the render settings, and how the levels change them |
| `core/signature.py` | `Signature`, `lost_names`: what the other departments rely on in a geometry or a rig |
| `core/reports.py` | `FileSummary`, `CleanReport`, `BuildReport`, `Finding`, `UsdFileError` |
| `infrastructure/usd_files.py` | open a file without the USD cache, follow and rewrite the paths in it |
| `services/format/inspection.py` | `inspect_file`: what a file holds |
| `services/format/cleaning.py` | `clean_file`: native export to department file, the export is never modified |
| `services/format/content.py` | removes what a department must not carry, variants included |
| `services/format/root.py` | one root, the name of the asset or the path of the element in its shot, links kept |
| `services/format/textures.py` | colour space of each texture |
| `services/format/signing.py` | writes the signature in a published model or rig, reads it back |
| `services/format/checking.py` | `check_file`: problems, blocking or warning, with where and why |
| `services/assembly/component.py` | `build_component`: the assembled asset |
| `services/assembly/assembly.py` | `build_assembly`: the decor |
| `services/assembly/shot.py` | `build_shot`: the shot |
| `services/assembly/render.py` | `build_render`: the settings, the AOVs and the camera of the render |
| `services/assembly/sequences.py` | an element in one file per image, read as USD value clips |
| `services/assembly/layers.py` | what the three builders share: files that cannot be read, new layers, copies of an asset |
| `services/assembly/fitting.py` | do the departments fit together: removed, changed and new parts, skin weights, UV sets, joints, units, default variants |
| `services/assembly/shot_fitting.py` | do the caches of a shot go with its assets: LOD |
| `services/assembly/shot_skeletons.py` | bind the skeleton of the rig to its animation, whatever its path, and check the joints |
| `services/assembly/variants.py` | the variants of an asset, nested sets and retired names included |
| `ui/cli.py` | `flux-usd inspect`, `clean`, `check`, `build-component`, `build-assembly`, `build-shot`, `build-render` |

```
python -m flux_usd clean export.usda hero_model.usd --department model --prim hero --fps 25
python -m flux_usd check hero_model.usd --department model --prim hero --fps 25
python -m flux_usd build-component hero.json hero/usd
python -m flux_usd clean export.usda hero01.usd --department anim --prim /assets/char/hero01 --fps 25
python -m flux_usd build-assembly street.json street/usd
python -m flux_usd build-shot sh0020.json sh0020/usd
python -m flux_usd build-render render.json sh0020/usd/render
```

Each result has its own folder. The caller names the file to open, `<file_stem>.usda`; the brick names the files beside it:

| Folder of | Beside the file to open |
| --- | --- |
| an asset | `payload.usda`, which stacks `mtl.usda`, `groom.usda`, `rig.usda`, `geo.usda`: one per published department |
| a decor | `payload.usda`, which stacks the set dressing over `contents.usda`, the list of the copies |
| a shot | `casting.usda`, which reads `casting/<file name of the asset>.usda`, one plain reference per cast asset; `animation.usda`, `simulation.usda`, `fx.usda` |

`--prim` is the name of the asset, or for a file of a shot (anim, cfx, fx) the path of its element. An anim or cfx file
only writes on an asset that the casting brings; an fx file brings its own geometry and materials.

`hero.json`, its paths relative to itself:
`{"name": "hero", "file_stem": "asset_hero", "geometry": "model/live/hero.usd", "look": "look/live/hero.usd"}`.
`rig` and `groom` are the other departments; `geometry` is the retopo when there is one, the model otherwise. A path to
`live/` follows the department, a path to a version freezes it. Another named assembly is another plan in another folder.

`made_on` says which files a department was made on, versions and never `live/`:
`"made_on": {"rig": {"geometry": "model/v004/hero.usd"}, "look": {"geometry": "model/v003/hero.usd"}}`. Their signatures
show what no count does:

| Code | The asset waits when | For |
| --- | --- | --- |
| `topology` | a part has other faces, or its points in another order | rig, groom |
| `uvSets` | a UV set was renamed or removed | look |
| `joints` | a joint was renamed, removed or inserted in a chain | groom, look, when `made_on` gives their rig |
| `newPart` | the geometry has a part that the rig never saw, without weights | rig |

Without `made_on`, or with a file cleaned before signatures existed, the report warns `notCompared`.

A part is declared rigid by the rig, with the usual USD skin weights in `constant` interpolation (`elementSize` 1, one joint):
on the part, or on a group above it. A new part put in such a group follows its joint without a new rig.

A variant is retired by the department that owns its set, on the root prim:
`customData = { dictionary retiredVariants = { string[] model = ["damaged"] } }`. The variant stays in the file. The
plan can retire more of them, `"retired": {"model": ["damaged"]}`, without a new publish. The component
no longer lists it, a shot that already picked it still loads it and gets a `retiredVariant` warning, and it
never makes the asset wait. Once the payload is loaded, USD itself lists the name again: a menu made from a loaded asset
must hide the names of `retiredVariants`, which the component repeats on its root.

The build waits, and writes nothing, when a file is unreadable or when the departments do not fit together; `"use_now":
true` builds anyway. A component already there still follows its `live/` paths: to hold it on the versions that go
together, build it with the paths of those versions. Build again after each publish: new work shows up alone, but the variant names and the size known
before loading are those of the last build.

`street.json` and `sh0020.json`, their paths relative to themselves too:

```json
{"name": "street", "file_stem": "set_street", "fps": 25,
 "copies": [{"name": "lamp01", "asset_type": "prop", "file": "lamp/usd/asset_lamp.usda",
             "variants": {"lod": "low"}}],
 "layers": ["dressing/live/street.usd"]}
```
```json
{"file_stem": "shot_010_0020", "fps": 25, "frame_range": [1001, 1100],
 "copies": [{"name": "hero01", "asset_type": "char", "file": "hero/usd/asset_hero.usda"}],
 "layers": {"layout": ["layout/live/sh0020.usd"], "sequence": ["light.usd", "decor.usd"]},
 "elements": {"animation": [{"prim": "/assets/char/hero01", "file": "anim/live/hero01.usd"}]},
 "removed": ["/sets/street"]}
```

`render.json` says how the shot is rendered. Its levels are the project, the sequence and the shot, the strongest last; each only
holds what it changes, so an AOV added to the first one reaches the shots that have choices of their own:

```json
{"file_stem": "sh0020_render", "shot": "sh0020/usd/sh0020.usda",
 "output": "$JOB/shots/sh0020/render/v001/sh0020.$F4.exr",
 "levels": [
  {"settings": {"resolution": [1920, 1080]},
   "aovs": {"key": {"source": "C.*<L.'key'>", "source_type": "lpe", "data_type": "color3f", "pixel_format": "color3h"}}},
  {"settings": {"samples": 256}},
  {"aovs": {"cryptoMaterial": false}}]}
```

The settings are `resolution`, `samples`, `engine` (`cpu`, `xpu`), `motion_blur`, `camera` and `overscan`. An AOV is `false` to turn it off, `true`
to take back one of the starting list (`AOVS`), or its description; `key` above is the light whose `karma:light:lpetag` is `key`. The
shot stacks the result as its `render` layer, and any machine with Houdini renders it, `JOB` being the root of the project.
The output folder has to be there, even with `--make-output-path`, which Houdini 22 only reads after its disk check:

```
husk --settings /Render/karma -f 1001 -n 1 sh0020/usd/sh0020.usda
```

`noCamera` blocks when nothing is under `/cameras`, `severalCameras` says which one was taken.

A groom publishes the curves alone, at rest: the skin exported with them is the one of the model, their materials belong to
the look. The weights of the curves are kept, for the shots without a groom cache. In a shot, a groom cache is a cfx file:
it replaces the points and turns those weights off.

An element may have one file per image: `"file": "fx/v004/frames/smoke01.####.usd"`, each image cleaned like a single file. The
shot reads them as value clips, `fx_smoke01_topology.usda` and `fx_smoke01_manifest.usda` beside it; the images stay where
they are and USD opens only those it shows. Whole numbers only. A missing image blocks (`missingImage`). Three images are
opened, whatever their number: `changingPrims` warns when they do not hold the same prims, `stillImages` when nothing in
them has a time. Measured with 300 images of 200 000 points (720 MB): the shot is built in 0.03 s and opened in 0.01 s.

A point cache only fits the LOD it was made on: `clean_file(..., lod="high")`, or `--lod high`, writes it in the anim or cfx
file, above the choice of the layout. `cacheLod` warns when a cache of meshes does not say it, or when something stronger
picks another one. A groom cache needs none: only meshes have LODs.

`stillHair` warns when a character is animated and its curves have neither weights nor a cache in the shot.

`joints` warns when an animation moves a joint that its rig does not have, does not name its joints, or finds no skeleton at
its path. Another order of the joints is not a problem: USD matches them by name.

In `elements`, anim files go under `animation`, cfx files under `simulation`, fx files under `fx`.

Blocking: unreadable file, frame rate other than the project's, texture without a colour space. The rest warns; going
past a warning, and writing why, is the job of the caller.

Limits: units are never converted, only compared. The content of a referenced USD is reported and not cleaned;
sublayers are merged. In an anim or cfx file, points without time
samples are removed: they are the rest shape.
The signature does not see points renumbered while the face indices stay the same, nor a part whose variants were all removed.

## Frozen versions

The files read each other through `live/`, which follows every publish. `resolver/` is a small USD plugin that opens
other versions instead, written in the file named by `FLUX_USD_PINS`:
`{"pins": {"../model/live/hero_live.usda": "../model/v003/hero_v003.usda"}}`, paths from the folder of that file.
A version that is missing opens nothing, never `live/`. Without the plugin the same files open, on `live/`.

It is compiled once per software, `python resolver/build.py HOUDINI_FOLDER OUTPUT_FOLDER` (Visual Studio Build Tools and
CMake), and proven by `python resolver/tests/check_in_houdini.py HOUDINI_FOLDER OUTPUT_FOLDER`. After the variable or the
file changes in an open session, call `RefreshContext` on the resolver, then reload the layers whose file moved.

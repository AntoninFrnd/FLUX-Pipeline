# flux_usd

Reads, cleans and checks one USD file written by the native export of Maya or Houdini, department by department
(model, look, rig, anim, camera), then assembles the published files. Imports nothing from FLUX, only `pxr`: usd-core in the backend, the one of the DCC
inside Maya and Houdini. The five departments share one code path: what differs is their row in `core/departments.py`.

`services/format/` works on one file. `services/assembly/` puts files together: it writes paths, never a copy of the work.

| Layer | Holds |
| --- | --- |
| `core/departments.py` | the table of the departments: what each keeps, writes, drops and checks |
| `core/component_plan.py` | `ComponentPlan`: the file of each department of one asset |
| `core/reports.py` | `FileSummary`, `CleanReport`, `BuildReport`, `Finding`, `UsdFileError` |
| `infrastructure/usd_files.py` | open a file without the USD cache, follow and rewrite the paths in it |
| `services/format/inspection.py` | `inspect_file`: what a file holds |
| `services/format/cleaning.py` | `clean_file`: native export to department file, the export is never modified |
| `services/format/content.py` | removes what a department must not carry, variants included |
| `services/format/root.py` | one root prim with the name of the entity, links kept |
| `services/format/textures.py` | colour space of each texture |
| `services/format/checking.py` | `check_file`: problems, blocking or warning, with where and why |
| `services/assembly/component.py` | `build_component`: the assembled asset |
| `services/assembly/fitting.py` | do the departments fit together: removed parts, skin weights, units, default variants |
| `services/assembly/variants.py` | the variants of an asset, nested sets included |
| `ui/cli.py` | `flux-usd inspect`, `clean`, `check`, `build-component` |

```
python -m flux_usd clean export.usda hero_model.usd --department model --name hero --fps 25
python -m flux_usd check hero_model.usd --department model --name hero --fps 25
python -m flux_usd build-component hero.json asset/usd/component/main
```

`hero.json`, its paths relative to itself:
`{"name": "hero", "file_stem": "hero_component", "geometry": "model/live/hero.usd", "look": "look/live/hero.usd"}`.
`rig` and `groom` are the other departments; `geometry` is the retopo when there is one, the model otherwise. A path to
`live/` follows the department, a path to a version freezes it. Another named assembly is another plan in another folder.

The build waits, and writes nothing, when a file is unreadable or when the departments do not fit together; `"use_now":
true` builds anyway. A component already there still follows its `live/` paths: to hold it on the versions that go
together, build it with the paths of those versions. Build again after each publish: new work shows up alone, but the variant names and the size known
before loading are those of the last build.

Blocking: unreadable file, frame rate other than the project's, texture without a colour space. The rest warns; going
past a warning, and writing why, is the job of the caller.

Limits: units are never converted, only compared. The content of a referenced USD is reported and not cleaned;
sublayers are merged. In an anim file, points without time samples are removed: they are the rest shape.
The fit is read from the files alone: same number of points in another order, or a renamed UV set, is not seen.

# flux_usd

Reads, cleans and checks one USD file written by the native export of Maya or Houdini, department by department
(model, look, rig, anim, camera). Imports nothing from FLUX, only `pxr`: usd-core in the backend, the one of the DCC
inside Maya and Houdini. Putting the department files together is not here yet.

| Layer | Holds |
| --- | --- |
| `core/departments.py` | the table of what each department keeps, writes and drops |
| `core/reports.py` | `FileSummary`, `CleanReport`, `Finding`, `UsdFileError` |
| `infrastructure/usd_files.py` | open a file without the USD cache, follow and rewrite the paths in it |
| `services/inspection.py` | `inspect_file`: what a file holds |
| `services/cleaning.py` | `clean_file`: native export to department file, the export is never modified |
| `services/content.py` | removes what a department must not carry, variants included |
| `services/root.py` | one root prim with the name of the entity, links kept |
| `services/textures.py` | colour space of each texture |
| `services/checking.py` | `check_file`: problems, blocking or warning, with where and why |
| `ui/cli.py` | `flux-usd inspect`, `clean`, `check` |

```
python -m flux_usd clean export.usda hero_model.usd --department model --name hero --fps 25
python -m flux_usd check hero_model.usd --department model --name hero --fps 25
```

Blocking: unreadable file, frame rate other than the project's, texture without a colour space. The rest warns; going
past a warning, and writing why, is the job of the caller.

Limits: units are never converted, only compared. The content of a referenced USD is reported and not cleaned;
sublayers are merged. In an anim file, points without time samples are removed: they are the rest shape.

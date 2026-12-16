# CONTEXT - `backend/features/importer/`

`api.py` is the door. The non-USD importer (entity -> file to load, file browser, import updates) lives in
`bricks/flux_importer` since bricks step 7; the door plugs in core.publish_store, the tokens and the modif logs.

Still here, inside the quarantined USD block until the USD rewrite: `anim_apply.py`, `library_import.py`,
`load_target.py`, `shot_anim.py`, `usd_probe.py` (re-exported unchanged by the door).

`rglob` sur projets OneDrive/serveur : mesurer avant d'optimiser.

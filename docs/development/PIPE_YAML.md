# pipe.yaml

One optional file per project, `<FLUX_ROOT>/DOSSIER_PROJETS/<project>/pipe.yaml`, written by hand. It says where the
data of the project comes from and which bricks the project uses. No file = everything native, every brick active.
Read by `backend/providers/manifest.py`; `GET /pipe/{project}` answers what was understood.

```yaml
version: 1
providers:              # default native for each
  entities: kitsu       # native | kitsu
  profile: kitsu        # native | kitsu
  locations: native     # native only
kitsu:                  # required when a provider is kitsu
  url: http://localhost/api
  token_env: FLUX_KITSU_TOKEN     # the name of the environment variable, never the token
bricks: [accounts, folders, production, roles, settings, system, flows, activity, review]
```

## bricks

The active bricks of the project. No key = every brick.

- Required, always in the list: `accounts`, `folders`, `production`, `roles`, `settings`, `system`. The rest of the pipe
  asks them at every step.
- Optional: `activity`, `calendar`, `dispatcher`, `flows`, `houdini_work`, `importer`, `launcher`, `notify`, `publisher`,
  `render`, `review`, `shelves`, `team`.

An inactive brick stays loaded, because one backend serves several projects. In this project:

- its Flows nodes are not in `GET /flows/catalog?project=<project>`, nor the DCC nodes built on them;
- a flow that uses one is refused by the validation and before a run, with a message that names the brick;
- without `flows` itself, no flow runs at all.

Its pages and its HTTP routes stay.

## Mistakes

An unknown key, provider or brick, or a required brick left out, makes the file unusable. It is never ignored: the
contract routes and the node catalog of the project answer 503 with the reason, its flows are refused, and
`GET /pipe/{project}` gives the reason in `error`.

The installed bricks are code, not configuration: `backend/brick_table.py`, one row per brick.

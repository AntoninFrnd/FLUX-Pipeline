# flux_activity

The project journal (publishes and events), the team chat of each project with its @mentions, and the
personal notification filter (ADR 0045). Every feed is an append-only log; the polled ones rotate into
monthly archives. Imports only `flux_runtime` from FLUX (import-linter contract
`flux-activity-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/records.py` | entry ids, time stamps, order, read state, portable `$FLUX/` paths |
| `core/history.py` | rotation limits, hot / cold split, monthly buckets |
| `core/chat.py` | project name check, @pings and mention targets, edits / deletes merged |
| `core/notifications.py` | assignments, follow keys, the reason an event concerns an artist |
| `core/ports.py` | `FeedStore`, `FeedFiles`, `Names`, `Emit` and the event kinds |
| `services/feeds.py` | `Feeds`: append with rotation, archives, read state |
| `services/journal.py`, `mentions.py`, `team_chat.py` | `Journal`, `Mentions`, `TeamChat` |
| `infrastructure/` | `FileStore` and `FolderFiles`: plain files under one FLUX root |
| `ui/cli.py` | `flux-activity --root DIR` with `events`, `mentions USER` or `log USER ACTION PROJECT` |
| `flow_nodes.py` | Flows node pack (ADR 0100 point 2): Notify, Ping, LogActivity, TeamReply (ids `flux.*`); imports the Flows node registry, contract, path helper and the Team command author name only; `use_activity` plugs the host's feed, chat, artists and channel rights |

An event of the journal holds `id`, `user`, `action`, `project`, `file`, `dest_folder`, `date`, `time`
and `read`. `text` is optional: what was said, written only when there is something (a comment).

The FLUX backend (`backend/features/activity/api.py`) plugs in its metadata repository (JSON or SQLite), its
paths (`core.paths`), the account aliases and the `core.events` bus; the HTTP routes stay in
`backend/routers/activity.py` (they also read Team, roles and Flows).

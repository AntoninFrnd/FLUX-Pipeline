# flux_team

What a project's team chat adds around its messages: channels (key, title, topic, type, read only, access, group,
order, archive), groups, reactions and pinned messages kept as per author journals, the files attached to a message
(copied by content, programs refused) and the channels each artist muted. The messages themselves live in
`flux_activity`. Imports only `flux_runtime` from FLUX (import-linter contract `flux-team-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/channels.py` | record fields, channel / group / reaction / pin rules, shown name, effective access, read only, muted |
| `core/attachments.py` | allowed extensions, size limit, stored names |
| `core/errors.py` | `TeamError` (message + HTTP status) |
| `core/ports.py` | `RecordJournal`, `AccessRule`, `ChannelRights` (+ `Standing`), `ProjectFolder` and the plain defaults |
| `infrastructure/plain_journal.py` | `PlainJournal`: the `<AUTHOR>.jsonl` journals read and appended as they are |
| `infrastructure/attachment_files.py` | copy into the attachment folder, find a stored file |
| `infrastructure/mutes_file.py` | `<users>/<artist>/team_mutes.json` read / write |
| `services/team_channels.py` | `TeamChannels`: read, write (lead rights, reaction author), hidden channels |
| `ui/cli.py` | `flux-team --folder F show`, `write USER OPS [--lead]`, `attach --into DIR SOURCE` |

The FLUX backend (`backend/features/team/api.py`) plugs in the project's team and attachment folders, the users
folder, the TOOL pages' journal (field checks, etag, compaction), the TOOL page access rule (people, roles, renamed
artists) and the project roles.

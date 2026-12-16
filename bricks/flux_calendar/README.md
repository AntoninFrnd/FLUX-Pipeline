# flux_calendar

The team calendar of a project: who commits to produce what, and when. An artist adds their own commitments or
proposes one to someone else, who accepts, postpones (later dates, then accepted) or declines; the owner marks
progress (not started, in progress, done). It also lists the publishes of a date range from the pipe's journal, for
the publish band of the calendar view. Imports only `flux_runtime` from FLUX (import-linter contract
`flux-calendar-imports-only-runtime`).

| Layer | Holds |
| --- | --- |
| `core/commitments.py` | the item rules: create, respond, update, delete, dates, permissions, history |
| `core/publishes.py` | day range, months of a range, publishes of a project selected once, oldest first |
| `core/errors.py` | `CalendarError` (bad request), `CalendarForbidden` (not yours) |
| `core/ports.py` | `CalendarStore`, `PublishJournal`, `SameUser`, `plain_same_user` |
| `infrastructure/calendar_file.py` | `CalendarFile`: one calendar.json as a store |
| `services/team_calendar.py` | `TeamCalendar`: load / save a project's calendar, the rules with names plugged in |
| `services/publish_history.py` | `publishes_between`: hot journal plus the archives of the months shown |
| `flow_nodes.py` | Flows node pack: `flux.find_publishes` (FindPublishes) lists the publishes of a date range, filtered by soft, type, name and artist; `use_calendar` plugs the host's journal and folder tokens, alone it says there is none. The only module that imports Flows |
| `ui/cli.py` | `flux-calendar --file F list`, `add`, `respond`, `delete` |

The FLUX backend (`backend/features/calendar/api.py`) plugs in its metadata repository, the activity journal and its
monthly archives, and the account aliases (renamed artists). Pings to the people concerned stay in the backend route.

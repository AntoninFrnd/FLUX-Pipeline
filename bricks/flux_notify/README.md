# flux_notify

FLUX phone notifications (ADR 0062, 0073, 0082, 0091): events (mention, task, retake, calendar, publish) queued on the
PC of whoever acts, grouped per person and sent as a private message by the project's Discord bot for an account
linked by `/link`, or by the project's webhook while the bot is offline. The bot (one host PC elected among those that
hold the DPAPI-encrypted token) answers `/link`, `/mentions`, `/calendar` and the action buttons under a DM.
Imports only `flux_runtime` from FLUX (import-linter contract `flux-notify-imports-only-runtime`); `websockets` only
on a PC that hosts a bot.

| Layer | Holds |
| --- | --- |
| `core/events.py` | event format, one-line text, digest, task / retake events from a production diff |
| `core/settings.py` | project and person settings rules, webhook masking, link code hash |
| `core/queue_rules.py` | queue item, backoff, expiry, next wake |
| `core/dm_buttons.py` | button ids, Discord components, postpone, entity lookup |
| `core/bot_texts.py` | slash commands, `/mentions` `/calendar` answers, Discord length rules |
| `core/ports.py` | `SetupFiles`, `People`, `Accounts`, `Mentions`, `Calendar`, `TaskBoard`, `PublishFeed`, callables |
| `infrastructure/relay_http.py` | stdlib HTTP, `SendResult`, webhook send |
| `infrastructure/machine_files.py` | this PC's folder: queue file, sent ids |
| `infrastructure/token_vault.py` | bot tokens encrypted with DPAPI |
| `infrastructure/bot_process.py` | local bot process lock, Startup shortcut, headless spawn |
| `infrastructure/standalone.py` | the CLI's ports: one setup folder, nobody known |
| `services/settings_store.py` | `NotifyStore`: settings, prefs, `/link`, bot shared files |
| `services/dispatcher.py` | `Dispatcher`: enqueue, flush, test message, worker thread |
| `services/hooks.py` | mention / production / publish events, background runner |
| `services/discord_bot.py` | REST, `BotRunner` (election + Gateway), `BotRegistry` |
| `services/bot_desk.py` | `BotDesk`: slash answers, DM buttons, clicks |
| `services/bot_host.py` | `BotHost`: start / stop / refresh, headless loop |
| `services/kit.py` | `assemble`: every service on one set of ports, process state |
| `ui/cli.py` | `flux-notify queue`, `flush`, `--setup DIR settings`, `tokens` |

The FLUX backend (`backend/features/notify/api.py`) plugs in the project setup folders, the accounts and User.json,
the aliases, the mention feed, the calendar, the production document and roles, the publish feed filter, the
logged-in user and the headless command of its install.

# features/notify - notifications Discord (ADR 0062, 0073, 0091)

Zero serveur : le FLUX **de celui qui agit** met l'evenement en file ; la notification part en message prive (DM)
du bot Discord du projet pour un compte lie par `/link`, ou par le webhook du projet (salon partage, mention) quand
le bot est hors ligne (repli garde par ADR 0091). Un relais absent ou en erreur ne bloque jamais une action.
ADR 0091 : ntfy, le pont Team <-> Discord (`discord_sync`, `discord_map`) et la commande `/chat` sont retires.

## Modules

Le moteur est la brique `bricks/flux_notify` (couches et modules : son `README.md`). Ici ne reste que la porte
`api.py` : elle branche sur les ports de la brique ce que seul FLUX connait (dossier `_flux_setup/` via `core.paths`,
comptes et `User.json`, alias, fil de mentions, calendrier, production et roles, utilisateur connecte, commande du bot
sans fenetre) et construit le kit a chaque appel (`kit()`). Noms publics : `on_mentions`, `on_production`, `on_publish`
(rendent la main tout de suite, thread, ne levent jamais), `kick_dispatch`, `load_outbox`, `start_discord_bots`,
`stop_discord_bots`, `run_discord_bot_cli` (`main.py --discord-bot`), `bot_status` (page Parametres), `machine_files`
(fichiers du PC, `%APPDATA%/FluxPipeline`). CLI seule : `flux notify queue|flush|settings|tokens`.
Bot, fichiers du partage (`_flux_setup/`, aucun jeton) : `collab.json` `notify.discord_bot` (`app_id`, `name`, `host`),
`discord_bot_alive.json` (presence du bot, ecrite par l'hebergeur toutes les 30 s, en ligne si < 120 s), `discord_links.json`
(codes `/link` hashes sha256, 10 min, retires une fois utilises), `notify_bot/<AUTEUR>.json` (DM deposes par les autres
postes, 24 h). Envoi pour un compte lie : ce PC heberge -> DM direct ; bot en ligne ailleurs -> file partagee ;
bot hors ligne -> webhook s'il existe (sans boutons), sinon nouvel essai. Les boutons voyagent avec la DM dans la file partagee (`components`). Bot hors ligne au moment du clic : Discord affiche "l'application n'a pas repondu" (limite acceptee, 0073 / 0082). Un identifiant tape a la main n'est jamais lie (`discord_linked_at` vide).
Anciens fichiers du pont (`discord_map.json`, `discord_webhooks_<projet>.json`) : plus lus, laisses en place.

Router : `routers/notify.py` (`/notify/me`, `/notify/me/test`, `/notify/me/discord_link`, `/notify/project/{p}` (PUT = role
`project_settings`), `/notify/project/{p}/bot` (PUT jeton = heberger ici, DELETE, role `project_settings`), `/notify/project/{p}/bot/background` (PUT, PC qui a le jeton : raccourci Demarrage + lancement / arret du mode sans fenetre), `/notify/status`).
Demarrage : `main.py` lifespan `start_discord_bots()` (projets dont le jeton est sur ce PC), `stop_discord_bots()` a l'arret.
Front : `app/src/api/notify.ts`, `app/src/pages/settings/DiscordSettings.tsx` (Parametres > User : Discord oui / non, lien,
test ; > Projet : bot, webhook de repli, regroupement), `DiscordLink.tsx` (etat lie / code `/link`, aussi dans l'accueil
`components/shared/WelcomeDialog.tsx`). Le code `/link` porte le nom Discord affiche (`discord_name` des prefs, vide si tape a la main).

## Regles

* Contenu : type + entite + auteur, plus le message du chat (mention) ou le titre du calendrier si `include_text` (defaut actif,
  ADR 0072), sur une ligne, 300 caracteres max. Jamais de chemin. Nom du projet seulement si coche.
  Webhook = salon partage : le message est lu par tout le salon.
* Immediat : mention, tache, retake. Regroupe (delai du projet, 5 min par defaut) : publish, calendrier.
* Destinataires d'un publish = filtre du fil personnel (ADR 0045, `notifications.reason_for`), seulement les comptes qui ont un canal.
* Logs : type + canal + statut. Jamais l'URL du webhook.
* Secrets dans le partage (2026-10-30) : lisibles par l'equipe, regenerables.

## Bot et rendus (retake Dave, verifie 2026-11-26)

Aucune action du bot (boutons Valider / Refuser, menus « Donner a » / « Decaler », `/link` `/mentions` `/calendar`, DM,
reprise d'hebergement entre PC) n'annule, ne tue ni ne relance un job Tractor ou un rendu local.

* `flux_notify.services.bot_desk` n'ecrit que `status` / `assignee` dans `production.json`, ou le calendrier et
  une mention. La brique n'importe que `flux_runtime` (contrat `flux-notify-imports-only-runtime`).
* Reprise d'hebergement : `gateway.cancel()` annule une tache asyncio locale, rien d'autre.
* Seul processus termine : le bot headless de ce PC (`ProcessLock.stop_headless`, reglage « arriere-plan » coupe).
  `ProcessLock.holder` ignore un verrou dont le PID appartient a un processus ne apres lui (PID reutilise par Windows :
  sans ce controle, un rendu local pouvait etre termine).
* Indirect, hors bot : un flow ecrit par un utilisateur peut observer des donnees (`event.when`...) et appeler
  `dispatcher.cancel`. Il reagirait pareil au meme changement fait dans l'app. Aucun flow livre ne le fait.

## Tests

Regles du moteur : `bricks/flux_notify/tests/` (relais = serveur HTTP local, aucun appel reseau reel). Porte, routes et liens entre features : `backend/tests/notify/`. `run_tests.py` met `FLUX_NOTIFY=0`
pour que les autres suites n'ecrivent jamais dans la vraie file.

## Futur (plugin officiel sur le graph)

`make_event` + `kit().dispatcher.enqueue` = futur node `Notify` ; les `hooks` = futurs `event.*`. Les reglages sont du JSON lisible par un flow.

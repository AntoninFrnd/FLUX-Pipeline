# features/team — chat d'equipe du widget TOOL `chat` (ADR 0077, 0091)

Autour du chat d'equipe existant (`features/activity/api.py`, brique `flux_activity`, `teamChat.json` du projet), sans serveur.
ADR 0091 : la page Team (`/team`), la presence, les liens d'appel et le pont Discord sont retires ; le chat vit dans
le widget TOOL `chat` (`app/src/pages/tool_pages/ChatWidget.tsx`). Les journaux `_flux_setup/team/` restent.

Le moteur est la brique `bricks/flux_team` (etape 7 des briques) ; ce dossier ne garde que la porte `api.py`.

| Ou | Role |
|---|---|
| `flux_team/core/channels.py` | Canaux (lead : nom, sujet, archive, `access` JSON qui voit le canal, ADR 0080 ; leads / sups voient tout, `#general` ouvert), reactions (une par auteur, retiree par son auteur) et messages epingles (lead). Groupes de canaux (ADR 0084) : `kind: group` (`name`, `order`), canal `type` text / voice / forum / announcement, `group` = rid du groupe, `order` ; leads. Le champ `call_link` reste accepte (anciens journaux) mais n'est plus affiche. |
| `flux_team/services/team_channels.py` | `TeamChannels` : lecture, ecriture (droits lead, auteur d'une reaction), canaux caches (`hidden_channels`). |
| `flux_team/infrastructure/attachment_files.py` | Fichiers joints COPIES dans `_flux_setup/team_files/<hash>.<ext>` (200 Mo max, programmes et scripts refuses). |
| `flux_team/infrastructure/mutes_file.py` | `user_spec/<artiste>/team_mutes.json` (`GET` / `PUT /team/{project}/mutes`), canaux / groupes en sourdine : pas de notification pour "Prevenir l'equipe" (`send_message(quiet=...)`), une @mention passe. |
| `api.py` (porte) | Branche les dossiers du projet (`core.paths`), le journal par auteur des pages TOOL (`flux_flows/services/page_data.py` : types des champs, etag, compaction), la regle d'acces d'une page TOOL (`flux_flows/core/pages.py` : personnes, roles, artistes renommes) et les roles du projet (`features.roles.api`). Une `TeamError` de la brique sort en `FlowStoreError` avec le meme statut. |

Edition / suppression (ADR 0084) : `features.activity.api.edit_message` (auteur) et `delete_message` (auteur ou lead) ajoutent
un enregistrement `{"op": "edit" | "delete", "target"}` au journal ; `get_messages` les fusionne (`edited`, supprime =
absent). Routes `PATCH` / `DELETE /activity/chat/{id}`. Un ancien message copie depuis Discord garde son champ `discord`.

Routes : `routers/team.py` (`/team/{project}/meta`, `/team/{project}/files`, `/team/{project}/mutes`), par la porte. Les
messages passent par `POST /activity/chat` (champs optionnels `channel`, `reply_to`, `attachments`, `notify_all`). Tests :
regles dans `bricks/flux_team/tests`, porte, chat et routes dans `tests/team/`. Sans FLUX : `flux team --folder F show`.

Options (P5, ADR 0084 ajout 2026-10-31) : canal `title` (renommer), `topic`, `read_only` (envoi 403 aux non-leads dans
`POST /activity/chat`), types `text voice forum announcement` (annonces = lecture seule), vocal `user_limit` (0 a 99) et
`voice_status` ; `#general` ne se renomme pas et reste texte ouvert. Groupe `access` herite par ses canaux sans acces
propre (`effective_access`, utilise par `hidden_channels`).

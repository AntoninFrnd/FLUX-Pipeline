// DiscordSettings.tsx - Discord notifications (ADR 0062, 0073, 0091), Parametres > Utilisateur and > Projet.
// User: Discord on / off, account linked by /link (DiscordLink.tsx) or an ID typed by hand when the
// project has no bot (webhook only), test.
// Project: the bot (token on the host PCs, invite), the webhook (fallback while the bot is offline,
// ADR 0073), grouping delay and text options. ntfy and the Team <-> Discord bridge are gone (ADR 0091).

import { useEffect, useState } from 'react'
import { BellRing, Bot, ChevronRight, Send, UserPlus, Users } from 'lucide-react'
import { toast } from 'sonner'
import { notifyApi, type NotifyBot, type NotifyChannel, type NotifyMe, type NotifyProject, type NotifyType } from '../../api/notify'
import { Btn, SecTitle } from '../../components/shared/ui'
import { DiscordLink } from './DiscordLink'
import { useTr } from '../../i18n'

const card = { padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 8 } as const
const row = { display: 'flex', alignItems: 'center', gap: 8 } as const
const hint = { fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.5 } as const
const label = { width: 100, fontSize: 11, color: 'var(--ink-2)', flex: 'none' } as const
const inputStyle = {
  height: 26, padding: '0 8px', fontSize: 11, background: 'var(--paper-2)', color: 'var(--ink)',
  border: '1px solid var(--rule-2)', borderRadius: 5, outline: 'none', boxSizing: 'border-box', flex: 1,
} as const
const selectStyle = { height: 24, fontSize: 11, background: 'var(--paper-2)', color: 'var(--ink)', border: '1px solid var(--rule-2)', borderRadius: 5 } as const
const SHARED_NOTE = 'Le texte envoyé : type, entité, auteur, et le message du chat ou le titre du calendrier si le projet l\'autorise. Jamais de chemin.'
const SHARED_NOTE_EN = 'The text sent: type, entity, author, and the chat message or the calendar title if the project allows it. Never a path.'
const DEV_PORTAL = 'https://discord.com/developers/applications'
const err = (e: unknown) => toast.error(e instanceof Error ? e.message : String(e))
// Per type opt-out (ADR 0091): what a DM can be about. Buttons: tasks, retakes, calendar proposals.
const TYPES: { id: NotifyType; label: string; labelEn: string }[] = [
  { id: 'task', label: 'Tâches assignées', labelEn: 'Assigned tasks' }, { id: 'retake', label: 'Retakes', labelEn: 'Retakes' }, { id: 'calendar', label: 'Calendrier', labelEn: 'Calendar' },
  { id: 'mention', label: 'Mentions', labelEn: 'Mentions' }, { id: 'publish', label: 'Publishs suivis', labelEn: 'Followed publishes' },
]

export function DiscordUser({ project }: { project: string | null }) {
  const { tr } = useTr()
  const [me, setMe] = useState<NotifyMe | null>(null)
  const [discordId, setDiscordId] = useState('')
  const [busy, setBusy] = useState(false)

  const load = (data: NotifyMe) => { setMe(data); setDiscordId(data.prefs.discord_id) }
  useEffect(() => { notifyApi.me(project).then(load).catch(err) }, [project])

  const save = async (patch: { channel?: NotifyChannel; discord_id?: string; muted?: NotifyType[] }, ok?: string) => {
    setBusy(true)
    try {
      const res = await notifyApi.setMe(patch, project)
      setMe(m => (m ? { ...m, prefs: res.prefs, has_channel: res.has_channel } : m))
      setDiscordId(res.prefs.discord_id)
      if (ok) toast.success(ok)
    } catch (e) { err(e) } finally { setBusy(false) }
  }
  const test = async () => {
    setBusy(true)
    try {
      const res = await notifyApi.test(project)
      if (res.ok) toast.success(tr('Test envoyé : regarde Discord', 'Test sent: check Discord'))
      else if (res.reason === 'no_channel') toast.error(tr('Discord pas prêt : lie ton compte (/link) ou demande un webhook au lead', 'Discord not ready: link your account (/link) or ask the lead for a webhook'))
      else toast.error(tr(`Envoi refusé par Discord (HTTP ${res.status ?? 0})`, `Sending refused by Discord (HTTP ${res.status ?? 0})`))
    } catch (e) { err(e) } finally { setBusy(false) }
  }

  if (!me) return null
  const on = me.prefs.channel === 'discord'
  return (
    <>
      <SecTitle>{tr('Notifications Discord', 'Discord notifications')}</SecTitle>
      <div className="card" style={card}>
        <label style={{ ...row, cursor: 'pointer' }}>
          <BellRing size={13} strokeWidth={1.75} color="var(--ink-3)" />
          <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)' }}>{tr('Messages privés du bot : mentions, tâches et retakes tout de suite ; publishs suivis et calendrier regroupés.', 'Private messages from the bot: mentions, tasks and retakes right away; followed publishes and calendar grouped.')}</span>
          <input type="checkbox" checked={on} disabled={busy}
            onChange={e => void save({ channel: e.target.checked ? 'discord' : 'none' }, e.target.checked ? tr('Notifications Discord activées', 'Discord notifications on') : tr('Notifications Discord coupées', 'Discord notifications off'))} />
        </label>

        {on && project && me.project_has_bot && <DiscordLink project={project} me={me} onChange={load} />}
        {on && !me.project_has_bot && (
          <>
            <div style={row}>
              <input style={inputStyle} value={discordId} placeholder={tr('Identifiant Discord (nombre)', 'Discord ID (number)')} disabled={busy}
                onChange={e => setDiscordId(e.target.value.replace(/\D/g, ''))} />
              <Btn sm ghost disabled={busy || discordId === me.prefs.discord_id}
                onClick={() => void save({ discord_id: discordId }, tr('Identifiant Discord enregistré', 'Discord ID saved'))}>{tr('Enregistrer', 'Save')}</Btn>
            </div>
            <div style={hint}>
              {tr('Sans bot, la notification arrive dans le salon du webhook avec une mention. Discord : Paramètres > Avancés > Mode développeur, puis clic droit sur ton nom > Copier l\'identifiant.', 'Without a bot, the notification arrives in the webhook channel with a mention. Discord: Settings > Advanced > Developer Mode, then right-click your name > Copy User ID.')}
              {!me.project_has_webhook && <> <b style={{ color: 'var(--warn)' }}>{tr('Le projet n\'a pas encore de bot ni de webhook', 'The project has no bot or webhook yet')}</b> {tr('(Paramètres > Projet, lead ou supervisor).', '(Settings > Project, lead or supervisor).')}</>}
            </div>
          </>
        )}

        {on && (
          <div style={{ ...row, flexWrap: 'wrap', gap: 10 }}>
            <span style={{ fontSize: 11, color: 'var(--ink-2)' }}>{tr('Recevoir :', 'Receive:')}</span>
            {TYPES.map(t => {
              const muted = me.prefs.muted ?? []
              const checked = !muted.includes(t.id)
              return (
                <label key={t.id} style={{ ...row, gap: 4, fontSize: 11, color: 'var(--ink-2)' }}>
                  <input type="checkbox" checked={checked} disabled={busy}
                    onChange={() => void save({ muted: checked ? [...muted, t.id] : muted.filter(m => m !== t.id) })} />
                  {tr(t.label, t.labelEn)}
                </label>
              )
            })}
          </div>
        )}
        {on && me.project_has_bot && (
          <div style={hint}>{tr('Sous un message de tâche, de retake ou de proposition du calendrier : Valider, Refuser, Décaler, Donner à. Le clic est enregistré par le PC qui héberge le bot ; bot hors ligne = « l\'application n\'a pas répondu ».', 'Under a task, retake or calendar proposal message: Approve, Reject, Postpone, Give to. The click is recorded by the PC hosting the bot; bot offline = "the application did not respond".')}</div>
        )}

        {on && (
          <div style={row}>
            <span style={{ flex: 1, ...hint }}>{tr(SHARED_NOTE, SHARED_NOTE_EN)}</span>
            <Btn sm ghost disabled={busy || !me.has_channel} onClick={() => void test()}><Send size={11} strokeWidth={1.75} /> {tr('Envoyer un test', 'Send a test')}</Btn>
          </div>
        )}
      </div>
    </>
  )
}

// Discord bot (ADR 0073): the token is typed on the PC that hosts the bot and stays there,
// encrypted. ADR 0082: a lead can type it on other PCs too; one hosts, the others take over
// when it leaves (FLUX closed, PC off). Other PCs only see its name, host and status.
function BotBody({ project, bot, ro, reload }: { project: string; bot: NotifyBot; ro: boolean; reload: () => Promise<void> }) {
  const { tr } = useTr()
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true)
    try { await fn(); setToken(''); await reload(); toast.success(ok) } catch (e) { err(e) } finally { setBusy(false) }
  }
  const off = ro || busy
  const hereIsHost = bot.online && bot.host === bot.this_pc
  const others = (bot.candidates ?? []).filter(c => c !== bot.this_pc)
  if (!bot.configured) {
    return (
      <>
        <div style={row}>
          <input style={inputStyle} type="password" value={token} disabled={off} placeholder={tr('Jeton du bot', 'Bot token')} aria-label={tr('Jeton du bot', 'Bot token')}
            onChange={e => setToken(e.target.value)} autoComplete="off" />
          <Btn sm primary disabled={off || !token.trim()} onClick={() => void run(() => notifyApi.setBot(project, token), tr('Bot enregistré sur ce PC', 'Bot saved on this PC'))}>{tr('Héberger ici', 'Host here')}</Btn>
        </div>
        <div style={hint}>
          <a href={DEV_PORTAL} target="_blank" rel="noreferrer" style={{ color: 'var(--accent-hi)' }}>{tr('Portail développeur', 'Developer portal')}</a> {tr(': New Application, puis Bot > Reset Token > Copy. Le jeton reste chiffré sur ce PC.', ': New Application, then Bot > Reset Token > Copy. The token stays encrypted on this PC.')}
        </div>
      </>
    )
  }
  return (
    <>
      <div style={row}>
        <Bot size={13} strokeWidth={1.75} color="var(--ink-3)" />
        <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)' }}>
          {bot.name} {tr('sur', 'on')} {bot.host}{hereIsHost ? tr(' (ce PC)', ' (this PC)') : ''} :{' '}
          <b style={{ color: bot.online ? 'var(--ok)' : 'var(--warn)' }}>{bot.online ? tr('en ligne', 'online') : tr('hors ligne', 'offline')}</b>
          {others.length > 0 && <span style={hint}> {tr('· secours :', '· backup:')} {others.join(', ')}</span>}
        </span>
        <Btn sm ghost disabled={off} onClick={() => void run(() => notifyApi.removeBot(project), tr('Bot retiré du projet', 'Bot removed from the project'))}>{tr('Retirer le bot', 'Remove the bot')}</Btn>
      </div>
      {!bot.online && <div style={{ ...hint, color: 'var(--warn)' }}>{tr('Hors ligne : les boutons des messages ne répondent pas et le webhook prend le relais. Ouvre FLUX sur un PC qui a le jeton, ou coche « En ligne même FLUX fermé » sur le PC hébergeur.', 'Offline: the message buttons do not respond and the webhook takes over. Open FLUX on a PC that has the token, or tick "Online even with FLUX closed" on the hosting PC.')}</div>}
      <div style={row}>
        {bot.hosted_here
          ? <>
              <span style={{ flex: 1, ...hint }}>{hereIsHost ? tr('Ce PC héberge le bot.', 'This PC hosts the bot.') : tr('Ce PC peut reprendre le bot.', 'This PC can take over the bot.')}</span>
              <Btn sm ghost disabled={off} onClick={() => void run(() => notifyApi.removeBot(project, true), tr('Ce PC n’héberge plus le bot', 'This PC no longer hosts the bot'))}>{tr('Retirer ce PC', 'Remove this PC')}</Btn>
            </>
          : <>
              <input style={inputStyle} type="password" value={token} disabled={off} placeholder={tr('Même jeton : ce PC devient secours', 'Same token: this PC becomes a backup')}
                onChange={e => setToken(e.target.value)} autoComplete="off" />
              <Btn sm ghost disabled={off || !token.trim()} onClick={() => void run(() => notifyApi.setBot(project, token), tr('Ce PC peut reprendre le bot', 'This PC can take over the bot'))}>{tr('Ajouter ce PC', 'Add this PC')}</Btn>
            </>}
      </div>
      {bot.hosted_here && (
        <label style={{ ...hint, display: 'flex', alignItems: 'center', gap: 6 }}>
          <input type="checkbox" checked={!!bot.background} disabled={busy}
            onChange={e => { const on = e.target.checked; void run(() => notifyApi.setBotBackground(project, on), on ? tr('Bot gardé en ligne quand FLUX est fermé', 'Bot kept online when FLUX is closed') : tr('Bot seulement quand FLUX est ouvert', 'Bot only when FLUX is open')) }} />
          {tr('En ligne même FLUX fermé (démarre avec Windows)', 'Online even with FLUX closed (starts with Windows)')}{bot.runs_in === 'headless' && tr(' : en arrière-plan', ': in the background')}
        </label>
      )}
      {bot.invite_url && (
        <div style={row}>
          <span style={{ flex: 1, ...hint }}>{tr('Le bot doit être sur un serveur Discord commun avec les artistes pour leur écrire.', 'The bot must share a Discord server with the artists to write to them.')}</span>
          <a href={bot.invite_url} target="_blank" rel="noreferrer" className="btn sm ghost" style={{ textDecoration: 'none' }}>
            <UserPlus size={11} strokeWidth={1.75} /> {tr('Inviter le bot', 'Invite the bot')}
          </a>
        </div>
      )}
    </>
  )
}

export function DiscordProjectSettings({ project }: { project: string }) {
  const { tr } = useTr()
  const [data, setData] = useState<NotifyProject | null>(null)
  const [webhook, setWebhook] = useState('')
  const [busy, setBusy] = useState(false)
  const [showMissing, setShowMissing] = useState(false)

  const load = (d: NotifyProject) => { setData(d); setWebhook(d.settings.discord_webhook) }
  useEffect(() => { setData(null); notifyApi.project(project).then(load).catch(err) }, [project])
  // The bot online status moves on its own (heartbeat 30 s): refresh it, not the field being typed.
  useEffect(() => {
    const t = setInterval(() => { notifyApi.project(project).then(setData).catch(() => undefined) }, 30000)
    return () => clearInterval(t)
  }, [project])

  const save = async (patch: Parameters<typeof notifyApi.setProject>[1], ok: string) => {
    setBusy(true)
    try {
      await notifyApi.setProject(project, patch)
      load(await notifyApi.project(project))
      toast.success(ok)
    } catch (e) { err(e) } finally { setBusy(false) }
  }

  if (!data) return null
  const s = data.settings
  const ro = !data.can_edit || busy
  const missing = data.without_channel.length
  return (
    <>
      <SecTitle>{tr('Notifications Discord', 'Discord notifications')}</SecTitle>
      <div className="card" style={card}>
        {!data.can_edit && <div style={hint}>{tr('Modifiable par un lead ou un supervisor.', 'Editable by a lead or a supervisor.')}</div>}

        <div style={{ ...hint, color: 'var(--ink-2)', fontWeight: 600 }}>{tr('Bot (messages privés avec boutons)', 'Bot (private messages with buttons)')}</div>
        <BotBody project={project} bot={data.bot} ro={ro} reload={async () => load(await notifyApi.project(project))} />

        <div style={{ ...hint, color: 'var(--ink-2)', fontWeight: 600, borderTop: '1px solid var(--rule)', paddingTop: 8 }}>{tr('Webhook (relais si le bot est hors ligne)', 'Webhook (fallback when the bot is offline)')}</div>
        <div style={row}>
          <input style={inputStyle} value={webhook} disabled={ro} placeholder="https://discord.com/api/webhooks/..."
            onChange={e => setWebhook(e.target.value)} />
          <Btn sm primary disabled={ro || webhook === s.discord_webhook} onClick={() => void save({ discord_webhook: webhook }, tr('Webhook enregistré', 'Webhook saved'))}>{tr('Enregistrer', 'Save')}</Btn>
        </div>
        <div style={hint}>{tr('Salon partagé : tout le salon lit la notification (mention de la personne), sans boutons.', 'Shared channel: the whole channel reads the notification (mention of the person), without buttons.')}</div>

        <div style={{ ...row, flexWrap: 'wrap', borderTop: '1px solid var(--rule)', paddingTop: 8 }}>
          <span style={label}>{tr('Regroupement', 'Grouping')}</span>
          <select value={s.digest_minutes} disabled={ro} onChange={e => void save({ digest_minutes: Number(e.target.value) }, tr('Délai enregistré', 'Delay saved'))} style={selectStyle}>
            {[1, 5, 10, 15, 30, 60].map(m => <option key={m} value={m}>{m} min</option>)}
          </select>
          <label style={{ ...row, fontSize: 11, color: 'var(--ink-2)' }}>
            <input type="checkbox" checked={s.include_project} disabled={ro}
              onChange={e => void save({ include_project: e.target.checked }, tr('Réglage enregistré', 'Setting saved'))} />
            {tr('Nom du projet', 'Project name')}
          </label>
          <label style={{ ...row, fontSize: 11, color: 'var(--ink-2)' }}>
            <input type="checkbox" checked={s.include_text} disabled={ro}
              onChange={e => void save({ include_text: e.target.checked }, tr('Réglage enregistré', 'Setting saved'))} />
            {tr('Message du chat et titre du calendrier', 'Chat message and calendar title')}
          </label>
        </div>

        <div style={{ ...row, borderTop: '1px solid var(--rule)', paddingTop: 8, cursor: missing ? 'pointer' : 'default' }}
          onClick={() => setShowMissing(v => !v)}>
          <Users size={13} strokeWidth={1.75} color={missing ? 'var(--warn)' : 'var(--ok)'} />
          <span style={{ fontSize: 11, color: 'var(--ink-3)' }}>
            {missing ? tr(`${missing} artiste${missing > 1 ? 's' : ''} sans Discord (ne reçoivent rien)`, `${missing} artist${missing > 1 ? 's' : ''} without Discord (receive nothing)`) : tr('Tous les artistes reçoivent les notifications', 'All artists receive the notifications')}
          </span>
          {missing > 0 && <ChevronRight size={12} strokeWidth={1.75} color="var(--ink-4)" style={{ transform: showMissing ? 'rotate(90deg)' : 'none' }} />}
        </div>
        {showMissing && missing > 0 && (
          <div style={{ ...hint, paddingLeft: 21 }}>
            {data.without_channel.join(', ')}{tr('. Chacun active Discord dans Paramètres > Utilisateur (avec le bot :', '. Each one enables Discord in Settings > User (with the bot:')} <b>/link</b> {tr('dans Discord).', 'in Discord).')}
          </div>
        )}
      </div>
    </>
  )
}

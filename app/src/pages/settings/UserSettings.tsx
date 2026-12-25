// UserSettings.tsx - Settings > User (retake 06): what belongs to the artist or this
// machine, never to the project. Moved from the title bar popover: work profile link
// (ADR 0042), workspace, UI accent, console colors (optionally following the accent),
// enabled software, language, UI reset, version. New: rename / delete one's own user,
// no longer hidden in the user switch menu.

import { useEffect, useState } from 'react'
import { Check, ChevronRight, FolderOpen, Pencil, RefreshCw, RotateCcw, Trash2, UserRound, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, type WorkspacesInfo } from '../../api/client'
import { Avatar, Btn, SecTitle } from '../../components/shared/ui'
import { useI18n, useTr } from '../../i18n'
import { ACCENT_PRESETS, applyAccentPreset, isCustomAccent } from '../../lib/accentPresets'
import { SOFTWARE } from '../../lib/dccs'
import { useEnabledDccs } from '../../hooks/useEnabledDccs'
import { forgetLocalFavorites } from '../../hooks/useFavorites'
import { useNavRail } from '../../hooks/useNavRail'
import { useTaskPanelPlace } from '../../hooks/useTaskPanelPlace'
import { useWorkProfile } from '../../WorkProfileContext'
import { useProject } from '../../ProjectContext'
import { openWorkProfile } from '../../components/shared/WorkProfileDialog'
import { openWelcome } from '../../components/shared/WelcomeDialog'
import { BridgesInstall } from './BridgesInstall'
import { DiscordUser } from './DiscordSettings'
import { FLOW_RIGHTS_EVENT } from '../../api/flows'

// Console log levels the user can recolor + a theme-neutral swatch default shown
// when there is no override yet (picking one writes the override).
const LOG_LEVELS: { key: string; labelKey: string; def: string }[] = [
  { key: 'debug',   labelKey: 'log.debug',   def: '#7a7f87' },
  { key: 'info',    labelKey: 'log.info',    def: '#c8ccd4' },
  { key: 'warning', labelKey: 'log.warning', def: '#f5a623' },
  { key: 'error',   labelKey: 'log.error',   def: '#e5484d' },
]
// The console accepts any CSS color: this one follows the accent live.
const ACCENT_COLOR = 'var(--accent-hi)'

const row = { display: 'flex', alignItems: 'center', gap: 8 } as const
const card = { padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 8 } as const
const inputStyle = {
  height: 26, padding: '0 8px', fontSize: 11, background: 'var(--paper-2)', color: 'var(--ink)',
  border: '1px solid var(--rule-2)', borderRadius: 5, outline: 'none', boxSizing: 'border-box',
} as const

export function UserSettings({ username }: { username: string }) {
  const { tr } = useTr()
  const { t, lang, setLang } = useI18n()
  const { project } = useProject()
  const [version, setVersion] = useState('')
  const [accentKey, setAccentKey] = useState('orange')
  const [logColors, setLogColors] = useState<Record<string, string>>({})
  const { isEnabled: isDccEnabled, setEnabled: setEnabledDccs } = useEnabledDccs()
  const workProfile = useWorkProfile()
  const [navRail, setNavRail] = useNavRail()
  const [taskPanelPlace, setTaskPanelPlace] = useTaskPanelPlace()

  useEffect(() => {
    api.getSettings().then(s => {
      const stored = s.theme?.accent ?? 'orange'
      setAccentKey(ACCENT_PRESETS.some(p => p.key === stored) || isCustomAccent(stored) ? stored : 'orange')
      setLogColors(s.log_colors ?? {})
    }).catch(() => {})
    window.electronAPI?.getAppVersion().then(setVersion).catch(() => {})
  }, [])

  const toggleDcc = (key: string) => {
    const current = SOFTWARE.map(s => s.key).filter(isDccEnabled)
    const next = current.includes(key) ? current.filter(k => k !== key) : [...current, key]
    void setEnabledDccs(next).catch(() => {})
  }
  const handleAccent = (key: string) => {
    setAccentKey(key)
    applyAccentPreset(key)
    void api.updateSettings({ theme_accent: key })
  }
  // Persist + broadcast console log-color overrides so the Console updates live.
  const pushLogColors = (next: Record<string, string>) => {
    setLogColors(next)
    window.dispatchEvent(new CustomEvent('flux:log-colors', { detail: next }))
    void api.updateSettings({ log_colors: next })
  }
  const followsAccent = logColors.info === ACCENT_COLOR
  const toggleFollowAccent = () => {
    const next = { ...logColors }
    if (followsAccent) delete next.info
    else next.info = ACCENT_COLOR
    pushLogColors(next)
  }
  const handleResetUi = () => {
    try { localStorage.removeItem('flux.ui.publisherRightWidth') } catch { /* blocked storage */ }
    window.dispatchEvent(new Event('flux:reset-ui'))
    toast.success(t('settings.resetUi'))
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 620 }}>
      <div style={{ fontSize: 11, color: 'var(--ink-3)' }}>{tr('Ces réglages ne concernent que toi (ou ce poste), jamais le projet.', 'These settings only concern you (or this machine), never the project.')}</div>

      <SecTitle>{t('settings.user')}</SecTitle>
      <OwnAccount username={username} />
      {project && <div><Btn sm ghost onClick={openWelcome}>{tr('Revoir l\'accueil (nom, profil, Discord)', 'See the welcome screen again (name, profile, Discord)')}</Btn></div>}

      <SecTitle>{tr('Profil de travail', 'Work profile')}</SecTitle>
      <div className="card" style={{ ...card, flexDirection: 'row', alignItems: 'center', cursor: 'pointer' }} role="button" tabIndex={0}
        onClick={openWorkProfile} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openWorkProfile() } }}>
        <UserRound size={13} strokeWidth={1.75} />
        <span style={{ flex: 1, fontSize: 11 }}>{workProfile.activeProfile ? tr(workProfile.activeProfile.name, workProfile.activeProfile.nameEn ?? workProfile.activeProfile.name) : tr('Profil', 'Profile')}</span>
        {workProfile.modified.length > 0 && <span style={{ fontFamily: 'var(--mono)', fontSize: 10.5, color: 'var(--warn)' }}>{tr('modifié', 'changed')}</span>}
        <ChevronRight size={12} strokeWidth={1.75} color="var(--ink-4)" />
      </div>

      <DiscordUser project={project} />

      <SecTitle>Flows</SecTitle>
      <FlowBoxes />

      <SecTitle>{t('settings.workspace')}</SecTitle>
      <Workspaces />

      <SecTitle>{t('settings.accent')}</SecTitle>
      <div className="card" style={card}>
        <div style={{ display: 'flex', gap: 6 }}>
          {ACCENT_PRESETS.map(p => {
            const active = accentKey === p.key
            return (
              <button key={p.key} type="button" title={p.label} aria-label={p.label} aria-pressed={active} onClick={() => handleAccent(p.key)}
                style={{ flex: 1, height: 24, borderRadius: 5, background: p.accent, cursor: 'pointer',
                  border: active ? '2px solid var(--ink)' : '2px solid transparent' }} />
            )
          })}
          <label title={tr('Couleur libre', 'Custom color')} aria-label={tr('Couleur libre', 'Custom color')}
            style={{ flex: 1, height: 24, borderRadius: 5, cursor: 'pointer', position: 'relative', overflow: 'hidden',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              color: 'var(--ink-2)', fontSize: 15, lineHeight: 1,
              background: isCustomAccent(accentKey) ? accentKey : 'var(--ink-4)',
              border: isCustomAccent(accentKey) ? '2px solid var(--ink)' : '2px solid transparent' }}>
            <input type="color" value={isCustomAccent(accentKey) ? accentKey : '#c8743a'}
              onChange={e => handleAccent(e.target.value)}
              style={{ position: 'absolute', inset: 0, opacity: 0, cursor: 'pointer', width: '100%', height: '100%' }} />
            {!isCustomAccent(accentKey) && '+'}
          </label>
        </div>
      </div>

      <div className="card" style={card}>
        <label style={{ ...row, fontSize: 11, color: 'var(--ink-2)', cursor: 'pointer' }}>
          <input type="checkbox" checked={navRail} onChange={e => setNavRail(e.target.checked)} style={{ margin: 0 }} />
          {t('settings.navRail')}
        </label>
        <div role="radiogroup" aria-label={tr('Tâche ouverte dans Production', 'Open task in Production')}
          style={{ ...row, gap: 14, fontSize: 11, color: 'var(--ink-2)' }}>
          <span>{tr('Tâche ouverte dans Production', 'Open task in Production')}</span>
          <label style={{ ...row, cursor: 'pointer' }}>
            <input type="radio" name="task-panel-place" checked={taskPanelPlace === 'row'} onChange={() => setTaskPanelPlace('row')} />
            {tr('sous sa ligne', 'under its row')}
          </label>
          <label style={{ ...row, cursor: 'pointer' }}>
            <input type="radio" name="task-panel-place" checked={taskPanelPlace === 'right'} onChange={() => setTaskPanelPlace('right')} />
            {tr('à droite', 'on the right')}
          </label>
        </div>
      </div>

      <SecTitle>{t('settings.logColors')}</SecTitle>
      <div className="card" style={card}>
        <label style={{ ...row, fontSize: 11, color: 'var(--ink-2)', cursor: 'pointer' }}>
          <input type="checkbox" checked={followsAccent} onChange={toggleFollowAccent} style={{ margin: 0 }} />
          {tr('Messages de la console à la couleur d\'accent', 'Console messages in the accent color')}
        </label>
        {LOG_LEVELS.map(l => {
          const locked = l.key === 'info' && followsAccent
          return (
            <div key={l.key} style={row}>
              <input type="color" disabled={locked}
                value={/^#/.test(logColors[l.key] ?? '') ? logColors[l.key] : l.def}
                onChange={e => pushLogColors({ ...logColors, [l.key]: e.target.value })}
                style={{ width: 26, height: 20, padding: 0, border: '1px solid var(--rule-2)', borderRadius: 5, background: 'transparent', cursor: locked ? 'default' : 'pointer', opacity: locked ? 0.4 : 1 }} />
              <span style={{ fontSize: 11, color: 'var(--ink-2)', flex: 1 }}>{t(l.labelKey)}{locked && ' · accent'}</span>
            </div>
          )
        })}
        {Object.keys(logColors).length > 0 && (
          <div><Btn sm ghost onClick={() => pushLogColors({})}><RotateCcw size={11} /> {t('settings.logColorsReset')}</Btn></div>
        )}
      </div>

      <SecTitle>{t('settings.dccs')}</SecTitle>
      <div className="card" style={{ ...card, display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '6px 10px' }}>
        {SOFTWARE.map(s => (
          <label key={s.key} style={{ ...row, fontSize: 11, color: 'var(--ink-2)', cursor: 'pointer' }}>
            <input type="checkbox" checked={isDccEnabled(s.key)} onChange={() => toggleDcc(s.key)} style={{ margin: 0 }} />
            {s.name}
          </label>
        ))}
      </div>
      <BridgesInstall />

      <SecTitle>{t('settings.language')}</SecTitle>
      <div style={{ display: 'flex', gap: 6 }}>
        {(['fr', 'en'] as const).map(l => (
          <Btn key={l} sm primary={lang === l} ghost={lang !== l} onClick={() => setLang(l)}>{l === 'fr' ? 'Français' : 'English'}</Btn>
        ))}
      </div>

      <SecTitle>{t('settings.interface')}</SecTitle>
      <div><Btn sm ghost onClick={handleResetUi}><RotateCcw size={11} /> {t('settings.resetUi')}</Btn></div>

      {version && <div style={{ fontSize: 11, color: 'var(--ink-4)', fontFamily: 'var(--mono)' }}>{t('settings.version')} {version}</div>}
    </div>
  )
}

// TD / Team TD boxes of the Flows (01 §7): root keys of User.json, NOT the "TD / Avance"
// interface profile. Team TD implies TD. A guard against mistakes, not security.
function FlowBoxes() {
  const { tr } = useTr()
  const [boxes, setBoxes] = useState<{ td: boolean; team_td: boolean } | null>(null)
  useEffect(() => {
    api.getUserData()
      .then(d => setBoxes({ td: d.flows_td === true || d.flows_team_td === true, team_td: d.flows_team_td === true }))
      .catch(() => setBoxes({ td: false, team_td: false }))
  }, [])
  const set = (next: { td: boolean; team_td: boolean }) => {
    const prev = boxes
    setBoxes(next)
    api.setUserData({ flows_td: next.td, flows_team_td: next.team_td })
      .then(() => window.dispatchEvent(new Event(FLOW_RIGHTS_EVENT)))
      .catch(() => { setBoxes(prev); toast.error(tr("Cases Flows non enregistrées", 'Flows boxes not saved')) })
  }
  const box = { ...row, fontSize: 11, color: 'var(--ink-2)', cursor: 'pointer' }
  return (
    <div className="card" style={card}>
      <label style={box}>
        <input type="checkbox" disabled={!boxes} checked={!!boxes?.td}
          onChange={e => set({ td: e.target.checked, team_td: e.target.checked && !!boxes?.team_td })}
          style={{ margin: 0 }} />
        {tr('TD : ouvrir l\'éditeur de flows, modifier mes flows perso, essais à blanc', 'TD: open the flow editor, edit my personal flows, dry runs')}
      </label>
      <label style={box}>
        <input type="checkbox" disabled={!boxes} checked={!!boxes?.team_td}
          onChange={e => set({ td: e.target.checked || !!boxes?.td, team_td: e.target.checked })}
          style={{ margin: 0 }} />
        {tr('Team TD : modifier les flows de l\'équipe et des projets, migrer les actions v1', 'Team TD: edit the team and project flows, migrate the v1 actions')}
      </label>
      <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>
        {tr('Garde-fou contre l\'erreur, pas une sécurité : n\'importe qui peut cocher ces cases. Distinct du profil de travail "TD / Avancé".', 'A guard against mistakes, not security: anyone can tick these boxes. Separate from the "TD / Advanced" work profile.')}
      </div>
    </div>
  )
}

// Rename or delete one's own user. The backend refuses to delete the active user, so
// deleting first switches to another (existing or new) user, then removes the old one.
function OwnAccount({ username }: { username: string }) {
  const { tr } = useTr()
  const { project } = useProject()
  const [mode, setMode] = useState<'idle' | 'rename' | 'delete'>('idle')
  const [value, setValue] = useState('')
  const [others, setOthers] = useState<string[]>([])
  const [next, setNext] = useState('')
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (mode !== 'delete') return
    api.listUsers().then(d => {
      const list = d.users.filter(u => u.toUpperCase() !== username.toUpperCase())
      setOthers(list); setNext(list[0] ?? '')
    }).catch(() => setOthers([]))
  }, [mode, username])

  const rename = async () => {
    const target = value.trim().toUpperCase()
    if (!target || target === username) { setMode('idle'); return }
    setBusy(true)
    try {
      const res = await api.renameUser(username, target)
      toast.success(res.message)
      window.location.reload()
    } catch (e) { toast.error(e instanceof Error ? e.message : tr('Échec du renommage', 'Renaming failed')); setBusy(false) }
  }
  const remove = async () => {
    const target = next.trim().toUpperCase()
    if (typed !== username || !target) return
    setBusy(true)
    try {
      await api.updateSettings({ username: target })
      forgetLocalFavorites()
      const res = await api.deleteUser(username, project || undefined)
      toast.success(res.message)
      window.location.reload()
    } catch (e) { toast.error(e instanceof Error ? e.message : tr('Échec de la suppression', 'Deletion failed')); setBusy(false) }
  }

  return (
    <div className="card" style={card}>
      <div style={row}>
        <Avatar ch={(username[0] ?? '?').toUpperCase()} size={22} />
        {mode === 'rename' ? (
          <input autoFocus value={value} onChange={e => setValue(e.target.value.toUpperCase())}
            onKeyDown={e => { if (e.key === 'Enter') void rename(); else if (e.key === 'Escape') setMode('idle') }}
            style={{ ...inputStyle, flex: 1, textTransform: 'uppercase' }} />
        ) : <span style={{ flex: 1, fontSize: 12, color: 'var(--ink)' }}>{username}</span>}
        {mode === 'rename' ? <>
          <Btn sm primary disabled={busy} onClick={() => void rename()}>{tr('Renommer', 'Rename')}</Btn>
          <Btn sm ghost onClick={() => setMode('idle')}>{tr('Annuler', 'Cancel')}</Btn>
        </> : mode === 'idle' && <>
          <Btn sm ghost onClick={() => { setValue(username); setMode('rename') }}><Pencil size={11} /> {tr('Renommer', 'Rename')}</Btn>
          <Btn sm ghost onClick={() => { setTyped(''); setMode('delete') }} style={{ color: 'var(--err)' }}><Trash2 size={11} /> {tr('Supprimer', 'Delete')}</Btn>
        </>}
      </div>
      {mode === 'delete' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 11, color: 'var(--ink-3)', lineHeight: 1.5 }}>
          <span>{tr('Supprime ton utilisateur et ses données (favoris, préférences). Tes publishs restent dans les projets.', 'Deletes your user and its data (favorites, preferences). Your publishes stay in the projects.')}</span>
          <label style={row}>{tr('Continuer en tant que', 'Continue as')}
            <input list="flux-other-users" value={next} onChange={e => setNext(e.target.value.toUpperCase())} placeholder={tr('NOUVEL ARTISTE', 'NEW ARTIST')}
              style={{ ...inputStyle, width: 180, textTransform: 'uppercase' }} />
            <datalist id="flux-other-users">{others.map(u => <option key={u} value={u} />)}</datalist>
          </label>
          <label style={row}>{tr('Tape', 'Type')} <code style={{ fontFamily: 'var(--mono)' }}>{username}</code> {tr('pour confirmer', 'to confirm')}
            <input value={typed} onChange={e => setTyped(e.target.value)} spellCheck={false}
              style={{ ...inputStyle, width: 180, borderColor: typed === username ? 'var(--err)' : 'var(--rule-2)' }} />
          </label>
          <div style={row}>
            <Btn sm disabled={busy || typed !== username || !next.trim()} onClick={() => void remove()}
              style={{ background: 'var(--err)', color: '#fff', borderColor: 'var(--err)' }}>{tr('Supprimer', 'Delete')} {username}</Btn>
            <Btn sm ghost onClick={() => setMode('idle')}>{tr('Annuler', 'Cancel')}</Btn>
          </div>
        </div>
      )}
      <OwnProfile />
      <OwnPassword />
    </div>
  )
}

// First / last name of the active artist (display only, the identifier does not change).
function OwnProfile() {
  const { tr } = useTr()
  const [first, setFirst] = useState('')
  const [last, setLast] = useState('')
  const [saved, setSaved] = useState({ first: '', last: '' })
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    api.getOwnProfile().then(p => {
      setFirst(p.first_name); setLast(p.last_name); setSaved({ first: p.first_name, last: p.last_name })
    }).catch(() => {})
  }, [])
  const dirty = first.trim() !== saved.first || last.trim() !== saved.last
  const save = async () => {
    setBusy(true)
    try {
      const p = await api.setOwnProfile(first.trim(), last.trim())
      setFirst(p.first_name); setLast(p.last_name); setSaved({ first: p.first_name, last: p.last_name })
      toast.success(tr('Nom enregistré', 'Name saved'))
    } catch (e) { toast.error(e instanceof Error ? e.message : tr('Échec de l\'enregistrement', 'Saving failed')) }
    setBusy(false)
  }
  return (
    <div style={{ ...row, borderTop: '1px solid var(--rule)', paddingTop: 8 }}>
      <input value={first} onChange={e => setFirst(e.target.value)} placeholder={tr('Prénom', 'First name')}
        onKeyDown={e => { if (e.key === 'Enter' && dirty) void save() }} style={{ ...inputStyle, flex: 1, minWidth: 0 }} />
      <input value={last} onChange={e => setLast(e.target.value)} placeholder={tr('Nom', 'Last name')}
        onKeyDown={e => { if (e.key === 'Enter' && dirty) void save() }} style={{ ...inputStyle, flex: 1, minWidth: 0 }} />
      <Btn sm disabled={busy || !dirty} onClick={() => void save()}>{tr('Enregistrer', 'Save')}</Btn>
    </div>
  )
}

// Set / change / remove the active artist's password. Not a security boundary.
function OwnPassword() {
  const { tr } = useTr()
  const [hasPassword, setHasPassword] = useState(false)
  const [open, setOpen] = useState(false)
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { api.getOwnProfile().then(p => setHasPassword(p.has_password)).catch(() => {}) }, [])
  const close = () => { setOpen(false); setCurrent(''); setNext(''); setConfirm('') }
  const apply = async (newPassword: string | undefined) => {
    if (newPassword !== undefined && newPassword.length < 4) { toast.error(tr('Mot de passe trop court (4 caractères minimum)', 'Password too short (4 characters minimum)')); return }
    if (newPassword !== undefined && newPassword !== confirm) { toast.error(tr('Les mots de passe ne correspondent pas', 'The passwords do not match')); return }
    setBusy(true)
    try {
      const r = await api.setOwnPassword(hasPassword ? current : undefined, newPassword)
      setHasPassword(r.has_password)
      toast.success(r.has_password ? tr('Mot de passe enregistré', 'Password saved') : tr('Mot de passe supprimé', 'Password removed'))
      close()
    } catch (e) { toast.error(e instanceof Error ? e.message : tr('Échec du changement de mot de passe', 'Password change failed')) }
    setBusy(false)
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, borderTop: '1px solid var(--rule)', paddingTop: 8 }}>
      <div style={row}>
        <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)' }}>
          {tr('Mot de passe :', 'Password:')} {hasPassword ? tr('défini', 'set') : tr('aucun', 'none')}
        </span>
        {!open && <Btn sm ghost onClick={() => setOpen(true)}>{hasPassword ? tr('Changer', 'Change') : tr('Définir', 'Set')}</Btn>}
        {!open && hasPassword && <Btn sm ghost style={{ color: 'var(--err)' }} onClick={() => { setOpen(true); setNext('') }}>{tr('Supprimer', 'Remove')}</Btn>}
      </div>
      {open && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {hasPassword && <input type="password" value={current} onChange={e => setCurrent(e.target.value)}
            placeholder={tr('Mot de passe actuel', 'Current password')} autoComplete="current-password" style={{ ...inputStyle, width: 240 }} />}
          <input type="password" value={next} onChange={e => setNext(e.target.value)}
            placeholder={tr('Nouveau mot de passe', 'New password')} autoComplete="new-password" style={{ ...inputStyle, width: 240 }} />
          <input type="password" value={confirm} onChange={e => setConfirm(e.target.value)}
            placeholder="Confirmation" autoComplete="new-password" style={{ ...inputStyle, width: 240 }} />
          <div style={row}>
            <Btn sm primary disabled={busy || !next || (hasPassword && !current)} onClick={() => void apply(next)}>{tr('Enregistrer', 'Save')}</Btn>
            {hasPassword && <Btn sm ghost disabled={busy || !current} style={{ color: 'var(--err)' }}
              title={tr('Retire le mot de passe (le mot de passe actuel est requis)', 'Removes the password (the current password is required)')} onClick={() => void apply(undefined)}>{tr('Supprimer le mot de passe', 'Remove the password')}</Btn>}
            <Btn sm ghost onClick={close}>{tr('Annuler', 'Cancel')}</Btn>
          </div>
        </div>
      )}
      <span style={{ fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.5 }}>
        {tr('Le mot de passe est un garde-fou entre artistes : quiconque a accès au dossier partagé peut le contourner.', 'The password is a guard between artists: anyone with access to the shared folder can get around it.')}
      </span>
    </div>
  )
}

// FLUX directories known on this machine. Exactly one is active (the backend keeps a
// single "workspace"): activating another one reloads the app on it. Removing only
// forgets the entry, no file is deleted, and the active one cannot be removed.
function Workspaces() {
  const { tr } = useTr()
  const { t } = useI18n()
  const [info, setInfo] = useState<WorkspacesInfo | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<string | null>(null)

  useEffect(() => { api.listWorkspaces().then(setInfo).catch(() => {}) }, [])

  const fail = (e: unknown) => toast.error(e instanceof Error ? e.message : String(e))
  const add = async () => {
    const path = await window.electronAPI?.openFolder()
    if (!path) return
    try { setInfo(await api.addWorkspace(path)) } catch (e) { fail(e) }
  }
  const activate = async (path: string) => {
    setBusy(path)
    try { await api.updateSettings({ workspace: path }); window.location.reload() }
    catch (e) { fail(e); setBusy(null) }
  }
  const remove = async (path: string) => {
    try { setInfo(await api.removeWorkspace(path)); setConfirm(null) } catch (e) { fail(e) }
  }

  return (
    <div className="card" style={{ ...card, gap: 4 }}>
      {(info?.workspaces ?? []).map(({ path, exists, active }) => (
          <div key={path} style={{ ...row, minHeight: 26 }}>
            <button type="button" role="radio" aria-checked={active} disabled={active || !!busy}
              title={active ? tr('Répertoire actif', 'Active directory') : tr('Activer ce répertoire', 'Activate this directory')} onClick={() => void activate(path)}
              style={{ width: 13, height: 13, flexShrink: 0, borderRadius: '50%', padding: 0, cursor: active ? 'default' : 'pointer',
                border: `1.5px solid ${active ? 'var(--accent)' : 'var(--ink-4)'}`,
                background: active ? 'radial-gradient(var(--accent) 45%, transparent 50%)' : 'transparent' }} />
            <span title={path} style={{ flex: 1, minWidth: 0, fontSize: 11.5, fontFamily: 'var(--mono)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              color: active ? 'var(--ink)' : exists ? 'var(--ink-3)' : 'var(--ink-4)' }}>{path}</span>
            {!exists && <span style={{ fontSize: 10.5, color: 'var(--warn)' }}>{tr('introuvable', 'not found')}</span>}
            {active ? <span style={{ fontSize: 10.5, color: 'var(--accent)' }}>{tr('actif', 'active')}</span>
              : busy === path ? <RefreshCw size={11} style={{ animation: 'spin 1s linear infinite' }} />
              : confirm === path ? <>
                <Btn sm ghost title={tr('Retirer de la liste (aucun fichier supprimé)', 'Remove from the list (no file deleted)')} onClick={() => void remove(path)} style={{ color: 'var(--err)' }}><Check size={11} /></Btn>
                <Btn sm ghost title={tr('Annuler', 'Cancel')} onClick={() => setConfirm(null)}><X size={11} /></Btn>
              </> : <>
                <Btn sm ghost disabled={!!busy || !exists} onClick={() => void activate(path)}>{tr('Activer', 'Activate')}</Btn>
                <Btn sm ghost disabled={!!busy} title={tr('Retirer de la liste', 'Remove from the list')} onClick={() => setConfirm(path)}><Trash2 size={11} /></Btn>
              </>}
          </div>
      ))}
      <div style={{ ...row, marginTop: 4 }}>
        <Btn sm ghost disabled={!!busy} onClick={() => void add()}><FolderOpen size={11} /> {t('settings.addDir')}</Btn>
      </div>
    </div>
  )
}

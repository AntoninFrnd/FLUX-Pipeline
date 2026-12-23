// SettingsPage.tsx - /settings, three scopes never mixed (retake 06, ADR 0046):
//   User    : the artist and this machine (UserSettings).
//   Projet  : the active project, shared by every artist (scope said before editing),
//             plus its artists (add / remove, role) and their accounts (create / rename /
//             delete).
//   Avance  : risky settings behind "Understand" (N8): project technique + publish
//             switches, Disque, Editeur de Template (moved from the Pipeline sidebar),
//             uninstall.
//   Doc     : the FLUX manual (FLUX_DOC, ADR 0049), embedded.
// Deep links: ?tab=user|project|advanced|doc&sub=settings|disk|templates. The old routes
// /advanced, /disk and /templates redirect here (App.tsx).

import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ClipboardList, Check, KeyRound, Lock, Pencil, Trash2, UserPlus, Users, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, type UserProfile } from '../../api/client'
import { rolesApi } from '../../api/roles'
import { EMPTY_NEW_ARTIST, NewArtistFields, newArtistError, newArtistPayload, type NewArtistValue } from '../FirstLaunch'
import { Btn, SecTitle } from '../../components/shared/ui'
import { ExpandPicker } from '../../components/shared/ExpandPicker'
import { openWorkProfile } from '../../components/shared/WorkProfileDialog'
import { useSettings } from '../../hooks/useSettings'
import { readSession, writeSession } from '../../hooks/useSessionState'
import { useProject } from '../../ProjectContext'
import { AdvancedSettings } from '../AdvancedSettings'
import { DiskUsage } from '../DiskUsage'
import { TemplateEditor } from '../TemplateEditor'
import { DocTab } from './DocTab'
import { AdvancedConfirm, UninstallConfirm } from './SettingsDialogs'
import { UserSettings } from './UserSettings'
import { ProjectRoles } from './ProjectRoles'
import { DiscordProjectSettings } from './DiscordSettings'
import { useTr } from '../../i18n'

type Tab = 'user' | 'project' | 'advanced' | 'doc'
type Sub = 'settings' | 'disk' | 'templates'
const TABS: { key: Tab; label: string; labelEn: string; hint: string; hintEn: string }[] = [
  { key: 'user',     label: 'User',   labelEn: 'User',     hint: 'Toi et ce poste', hintEn: 'You and this machine' },
  { key: 'project',  label: 'Projet', labelEn: 'Project',  hint: 'Le projet actif, pour tous ses artistes', hintEn: 'The active project, for all its artists' },
  { key: 'advanced', label: 'Avancé', labelEn: 'Advanced', hint: 'Réglages à risque (confirmation)', hintEn: 'Risky settings (confirmation)' },
  { key: 'doc',      label: 'Doc',    labelEn: 'Doc',      hint: 'Manuels de FLUX et des Flows', hintEn: 'FLUX and Flows manuals' },
]
const SUBS: { key: Sub; label: string; labelEn: string }[] = [
  { key: 'settings', label: 'Réglages', labelEn: 'Settings' }, { key: 'disk', label: 'Disque', labelEn: 'Disk' }, { key: 'templates', label: 'Éditeur de Template', labelEn: 'Template Editor' },
]
const UNLOCK_KEY = 'settings.advancedUnlocked'

export function SettingsPage() {
  const { tr } = useTr()
  const [params, setParams] = useSearchParams()
  const { settings } = useSettings()
  const tab = (TABS.some(t => t.key === params.get('tab')) ? params.get('tab') : 'user') as Tab
  const sub = (SUBS.some(s => s.key === params.get('sub')) ? params.get('sub') : 'settings') as Sub
  const [unlocked, setUnlocked] = useState(() => readSession<boolean>(UNLOCK_KEY) === true)
  const [asking, setAsking] = useState(false)
  // Avance (or a deep link to it) asks once per session.
  useEffect(() => { if (tab === 'advanced' && !unlocked) setAsking(true) }, [tab, unlocked])

  const go = (next: Tab, nextSub?: Sub) => setParams(nextSub ? { tab: next, sub: nextSub } : { tab: next }, { replace: true })

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <div className="page-toolbar" style={{ gap: 6 }}>
        {TABS.map(t => (
          <Btn key={t.key} sm primary={tab === t.key} ghost={tab !== t.key} title={tr(t.hint, t.hintEn)} onClick={() => go(t.key)}>{tr(t.label, t.labelEn)}</Btn>
        ))}
        {tab === 'advanced' && unlocked && <>
          <div style={{ width: 1, height: 18, background: 'var(--rule-2)', margin: '0 6px' }} />
          <ExpandPicker title="Section" value={sub} options={SUBS.map(s => ({ value: s.key, label: tr(s.label, s.labelEn) }))} onChange={v => go('advanced', v as Sub)} />
        </>}
      </div>

      {tab === 'doc' ? (
        <DocTab />
      ) : tab === 'advanced' && unlocked && sub !== 'settings' ? (
        // Disk and Template Editor keep their own full-page layout.
        <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
          {sub === 'disk' ? <DiskUsage /> : <TemplateEditor />}
        </div>
      ) : (
        <div style={{ flex: 1, overflowY: 'auto', padding: '16px 24px 24px' }}>
          {tab === 'user' && settings && <UserSettings username={settings.username ?? ''} />}
          {tab === 'project' && <ProjectTab currentUser={settings?.username ?? ''} />}
          {tab === 'advanced' && unlocked && <AdvancedTab />}
          {tab === 'advanced' && !unlocked && !asking && (
            <div style={{ fontSize: 11, color: 'var(--ink-3)' }}>
              {tr('Réglages avancés verrouillés.', 'Advanced settings locked.')} <Btn sm ghost onClick={() => setAsking(true)}>{tr('Déverrouiller', 'Unlock')}</Btn>
            </div>
          )}
        </div>
      )}

      {asking && createPortal(
        <AdvancedConfirm
          onCancel={() => { setAsking(false); if (!unlocked) go('user') }}
          onConfirm={() => { writeSession(UNLOCK_KEY, true); setUnlocked(true); setAsking(false) }}
        />, document.body)}
    </div>
  )
}

function ProjectTab({ currentUser }: { currentUser: string }) {
  const { tr } = useTr()
  const { project } = useProject()
  const navigate = useNavigate()
  // The list of artists and the list of their accounts are read again when one of them changes the project's artists.
  const [version, setVersion] = useState(0)
  const artistsChanged = () => setVersion(v => v + 1)
  if (!project) return <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('Aucun projet actif : choisis-en un pour voir ses réglages.', 'No active project: pick one to see its settings.')}</div>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 760 }}>
      <div className="card" style={{ padding: '8px 12px', fontSize: 11, color: 'var(--ink-2)', lineHeight: 1.5, borderColor: 'var(--rule-3)' }}>
        {tr('Portée : projet', 'Scope: project')} <b>{project}</b>{tr('. Une modification ici s\'applique à tous les artistes du projet.', '. A change here applies to all the artists of the project.')}
      </div>
      <AdvancedSettings part="project" />
      <SecTitle>{tr('Profils de travail partagés', 'Shared work profiles')}</SecTitle>
      <div className="card" style={{ padding: '10px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
        <Users size={14} strokeWidth={1.75} color="var(--ink-3)" />
        <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)' }}>{tr('Profils de rôle proposés à tout le projet (enregistrer, partager).', 'Role profiles offered to the whole project (save, share).')}</span>
        <Btn sm ghost onClick={openWorkProfile}>{tr('Ouvrir', 'Open')}</Btn>
      </div>
      <SecTitle>{tr('Départements et statuts', 'Departments and statuses')}</SecTitle>
      <div className="card" style={{ padding: '10px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
        <ClipboardList size={14} strokeWidth={1.75} color="var(--ink-3)" />
        <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)' }}>{tr('Colonnes, statuts et dépendances du suivi : Production > Paramètres.', 'Columns, statuses and tracking dependencies: Production > Settings.')}</span>
        <Btn sm ghost onClick={() => navigate('/production')}>Production</Btn>
      </div>
      <ProjectRoles project={project} version={version} onChange={artistsChanged} />
      <SecTitle>{tr('Comptes des artistes du projet', 'Accounts of the project artists')}</SecTitle>
      <NewArtist project={project} onCreated={artistsChanged} />
      <OtherUsers currentUser={currentUser} version={version} />
      <DiscordProjectSettings project={project} />
      <div style={{ fontSize: 11.5, color: 'var(--ink-4)' }}>{tr('Unités USD, OCIO, variables d\'env et stockage des versions : onglet Avancé.', 'USD units, OCIO, env variables and version storage: Advanced tab.')}</div>
    </div>
  )
}

function AdvancedTab() {
  const { tr } = useTr()
  const [uninstall, setUninstall] = useState(false)
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 760 }}>
      <AdvancedSettings part="advanced" />
      <SecTitle>{tr('Désinstaller', 'Uninstall')}</SecTitle>
      <div><Btn sm ghost onClick={() => setUninstall(true)} style={{ color: 'var(--err)' }}><Trash2 size={11} /> {tr('Désinstaller FLUX', 'Uninstall FLUX')}</Btn></div>
      {uninstall && createPortal(<UninstallConfirm onCancel={() => setUninstall(false)} />, document.body)}
    </div>
  )
}

// Create an artist from first + last name (identifier computed by the backend, optional
// password) and put them on the project. Lead or supervisor: nobody else may add an artist.
function NewArtist({ project, onCreated }: { project: string; onCreated: () => void }) {
  const { tr } = useTr()
  const [value, setValue] = useState<NewArtistValue>(EMPTY_NEW_ARTIST)
  const [busy, setBusy] = useState(false)
  const [mayAdd, setMayAdd] = useState(false)
  useEffect(() => {
    let alive = true
    setMayAdd(false)
    rolesApi.get(project).then(r => { if (alive) setMayAdd(r.me.can.manage_roles) }).catch(() => { /* stays hidden */ })
    return () => { alive = false }
  }, [project])
  const create = async () => {
    const err = newArtistError(value)
    if (err) { toast.error(err); return }
    setBusy(true)
    try {
      const { id } = await api.createUser({ ...newArtistPayload(value), switch: false })
      await rolesApi.set(project, id, 'artist')
      setValue(EMPTY_NEW_ARTIST)
      toast.success(tr(`${id} est créé et sur le projet`, `${id} is created and on the project`))
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false); onCreated() }
  }
  if (!mayAdd) return null
  const ready = !!value.first.trim() && !!value.last.trim()
  return (
    <div className="card" style={{ padding: '8px 12px', display: 'flex', alignItems: 'flex-start', gap: 8 }}>
      <UserPlus size={14} strokeWidth={1.75} color="var(--ink-3)" style={{ marginTop: 6 }} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <NewArtistFields compact value={value} onChange={setValue} onSubmit={() => void create()} />
      </div>
      <Btn sm ghost disabled={busy || !ready} title={tr('Crée le compte de l\'artiste et le met sur le projet', 'Creates the account of the artist and puts them on the project')} onClick={() => void create()}>{tr('Créer et ajouter', 'Create and add')}</Btn>
    </div>
  )
}

// First / last name of an artist being renamed, with the identifier it would get (server
// side: initials of the last name, ADR 0079; no last name = the first name alone).
function RenameFields({ user, first, last, onChange, onSubmit, onCancel }: {
  user: string; first: string; last: string
  onChange: (first: string, last: string) => void; onSubmit: () => void; onCancel: () => void
}) {
  const { tr } = useTr()
  const [preview, setPreview] = useState<string | null>(null)
  useEffect(() => {
    if (!first.trim()) { setPreview(null); return }
    let alive = true
    const t = setTimeout(() => {
      api.previewRename(user, first.trim(), last.trim())
        .then(r => { if (alive) setPreview(r.id) })
        .catch(() => { if (alive) setPreview(null) })
    }, 300)
    return () => { alive = false; clearTimeout(t) }
  }, [user, first, last])
  const input: React.CSSProperties = {
    flex: 1, minWidth: 0, height: 24, padding: '0 6px', fontSize: 11, background: 'var(--paper-2)',
    color: 'var(--ink)', border: '1px solid var(--rule-3)', borderRadius: 5,
  }
  const key = (e: React.KeyboardEvent) => { if (e.key === 'Enter') onSubmit(); if (e.key === 'Escape') onCancel() }
  return (
    <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 4 }}>
      <div style={{ display: 'flex', gap: 6 }}>
        <input autoFocus value={first} placeholder={tr('Prénom', 'First name')} onChange={e => onChange(e.target.value, last)} onKeyDown={key} style={input} />
        <input value={last} placeholder={tr('Nom (facultatif)', 'Last name (optional)')} onChange={e => onChange(first, e.target.value)} onKeyDown={key} style={input} />
      </div>
      <span style={{ fontSize: 10.5, color: 'var(--ink-3)', fontFamily: 'var(--mono)' }}>
        {preview ? `${user} → ${preview}${preview === user ? tr(' (identifiant inchangé)', ' (identifier unchanged)') : ''}` : tr('Identifiant : (prénom requis)', 'Identifier: (first name required)')}
      </span>
    </div>
  )
}

// Rename / delete the accounts of the OTHER artists of the project. One's own user is in the User tab.
// Rename = first / last name for a lead or supervisor; delete = supervisor.
function OtherUsers({ currentUser, version }: { currentUser: string; version: number }) {
  const { tr } = useTr()
  const { project } = useProject()
  const [profiles, setProfiles] = useState<UserProfile[]>([])
  const [renaming, setRenaming] = useState<string | null>(null)
  const [names, setNames] = useState({ first: '', last: '' })
  const [confirm, setConfirm] = useState<string | null>(null)
  const [confirmReset, setConfirmReset] = useState<string | null>(null)
  const refresh = () => Promise.all([api.listUserProfiles(), api.listUsers(project)])
    .then(([all, onProject]) => setProfiles(all.profiles.filter(p => onProject.users.includes(p.id) && p.id.toUpperCase() !== currentUser.toUpperCase())))
    .catch(() => setProfiles([]))
  useEffect(() => { void refresh() }, [currentUser, project, version])   // eslint-disable-line react-hooks/exhaustive-deps
  const run = async (call: () => Promise<{ message: string }>) => {
    try { toast.success((await call()).message); setRenaming(null); setConfirm(null); setConfirmReset(null); await refresh() }
    catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }   // 403 messages explain the needed role
  }
  const proj = project || undefined
  if (!profiles.length) return <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('Aucun autre artiste sur ce projet.', 'No other artist on this project.')}</div>
  return (
    <div className="card" style={{ padding: '4px 12px' }}>
      {profiles.map(p => { const u = p.id; const full = `${p.first_name} ${p.last_name}`.trim(); return (
        <div key={u} style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '5px 0', borderBottom: '1px solid var(--rule)' }}>
          {renaming === u
            ? <RenameFields user={u} first={names.first} last={names.last} onChange={(first, last) => setNames({ first, last })}
                onSubmit={() => void run(() => api.renameUserByName(u, names.first.trim(), names.last.trim(), proj))}
                onCancel={() => setRenaming(null)} />
            : <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)', display: 'flex', alignItems: 'center', gap: 6 }}>
                {full ? `${full} (${u})` : u}
                {p.has_password && <Lock size={10} strokeWidth={1.75} color="var(--ink-4)" />}
              </span>}
          {renaming === u ? <>
            <Btn sm ghost title={tr('Valider', 'Confirm')} disabled={!names.first.trim()}
              onClick={() => void run(() => api.renameUserByName(u, names.first.trim(), names.last.trim(), proj))}><Check size={11} /></Btn>
            <Btn sm ghost title={tr('Annuler', 'Cancel')} onClick={() => setRenaming(null)}><X size={11} /></Btn>
          </> : confirm === u ? <>
            <span style={{ fontSize: 11, color: 'var(--err)' }}>{tr('Supprimer', 'Delete')} {u} {tr('et ses données ?', 'and their data?')}</span>
            <Btn sm ghost title={tr('Confirmer', 'Confirm')} onClick={() => void run(() => api.deleteUser(u, proj))} style={{ color: 'var(--err)' }}><Check size={11} /></Btn>
            <Btn sm ghost title={tr('Annuler', 'Cancel')} onClick={() => setConfirm(null)}><X size={11} /></Btn>
          </> : confirmReset === u ? <>
            <span style={{ fontSize: 11, color: 'var(--err)' }}>{tr('Réinitialiser le mot de passe de', 'Reset the password of')} {u} ?</span>
            <Btn sm ghost title={tr('Confirmer', 'Confirm')}
              onClick={() => void run(async () => { await api.resetUserPassword(u, proj ?? ''); return { message: tr(`Mot de passe de ${u} réinitialisé`, `Password of ${u} reset`) } })}
              style={{ color: 'var(--err)' }}><Check size={11} /></Btn>
            <Btn sm ghost title={tr('Annuler', 'Cancel')} onClick={() => setConfirmReset(null)}><X size={11} /></Btn>
          </> : <>
            {p.has_password && <Btn sm ghost title={tr('Réinitialiser le mot de passe', 'Reset the password')} onClick={() => { setConfirmReset(u); setRenaming(null); setConfirm(null) }}><KeyRound size={11} /></Btn>}
            <Btn sm ghost title={tr('Renommer (prénom et nom)', 'Rename (first and last name)')} onClick={() => {
              setRenaming(u); setConfirm(null); setConfirmReset(null)
              // Artists without a profile: their identifier is their first name.
              setNames({ first: p.first_name || u.charAt(0) + u.slice(1).toLowerCase(), last: p.last_name })
            }}><Pencil size={11} /></Btn>
            <Btn sm ghost title={tr('Supprimer', 'Delete')} onClick={() => { setConfirm(u); setRenaming(null); setConfirmReset(null) }}><Trash2 size={11} /></Btn>
          </>}
        </div>
      )})}
    </div>
  )
}

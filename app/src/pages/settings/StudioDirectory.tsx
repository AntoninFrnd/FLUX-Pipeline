// StudioDirectory.tsx - Parametres > Projet > Repertoire du studio: every artist who has a FLUX account, on the open
// project or not. Lead: create an artist, put them on the project or take them off, rename, reset a password.
// Supervisor: delete an account. Removing someone always asks which of the two is meant: off this project (account and
// files stay) or the whole FLUX account. One's own account is managed in the User tab.

import { useEffect, useState } from 'react'
import { Check, KeyRound, Lock, Pencil, Trash2, UserPlus, X } from 'lucide-react'
import { toast } from 'sonner'
import { api, type UserProfile } from '../../api/client'
import { rolesApi, type RolesSummary } from '../../api/roles'
import { EMPTY_NEW_ARTIST, NewArtistFields, newArtistError, newArtistPayload, type NewArtistValue } from '../FirstLaunch'
import { Btn, SecTitle } from '../../components/shared/ui'
import { useTr } from '../../i18n'

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e))
const fullName = (p: UserProfile) => `${p.first_name} ${p.last_name}`.trim()

// `onChange`: an account or the project's artists changed. `version`: they changed elsewhere, read them again.
export function StudioDirectory({ project, version, onChange }: { project: string; version: number; onChange: () => void }) {
  const { tr } = useTr()
  const [profiles, setProfiles] = useState<UserProfile[]>([])
  const [roles, setRoles] = useState<RolesSummary | null>(null)
  const [search, setSearch] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { setRoles(null) }, [project])
  useEffect(() => {
    let alive = true
    Promise.all([api.listUserProfiles(), rolesApi.get(project)])
      .then(([all, summary]) => { if (alive) { setProfiles(all.profiles); setRoles(summary) } })
      .catch(e => { if (alive) toast.error(errorText(e)) })
    return () => { alive = false }
  }, [project, version])

  // True when the call passed: the row then closes what it had open. A 403 message says which role is needed.
  const run = async (call: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await call()
      toast.success(done)
      return true
    } catch (e) {
      toast.error(errorText(e))
      return false
    } finally {
      setBusy(false)
      onChange()
    }
  }

  if (!roles) return null
  const wanted = search.trim().toLowerCase()
  const shown = profiles.filter(p => `${fullName(p)} ${p.id}`.toLowerCase().includes(wanted))
  return (
    <>
      <SecTitle>{tr('Répertoire du studio', 'Studio directory')}</SecTitle>
      {roles.me.can.manage_roles && <NewArtist project={project} busy={busy} run={run} />}
      <div className="card" style={{ padding: '6px 12px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, paddingBottom: 6 }}>
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder={tr('Chercher un artiste', 'Search an artist')} style={{ ...inputStyle, maxWidth: 220 }} />
          <span style={{ flex: 1, textAlign: 'right', fontSize: 11, color: 'var(--ink-4)' }}>
            {tr(`${profiles.length} artistes, ${profiles.length - roles.others.length} sur ${project}`, `${profiles.length} artists, ${profiles.length - roles.others.length} on ${project}`)}
          </span>
        </div>
        {shown.map(p => <ArtistRow key={`${project}/${p.id}`} artist={p} roles={roles} busy={busy} run={run} />)}
        {!shown.length && <div style={{ padding: '6px 0', fontSize: 11, color: 'var(--ink-4)' }}>{tr('Aucun artiste trouvé.', 'No artist found.')}</div>}
      </div>
    </>
  )
}

type Run = (call: () => Promise<unknown>, done: string) => Promise<boolean>

const inputStyle: React.CSSProperties = {
  flex: 1, minWidth: 0, height: 24, padding: '0 6px', fontSize: 11, background: 'var(--paper-2)',
  color: 'var(--ink)', border: '1px solid var(--rule-3)', borderRadius: 5,
}
const danger: React.CSSProperties = { color: 'var(--err)' }

// Create an artist from first + last name (identifier computed by the backend, optional password), on the project or
// only in the directory.
function NewArtist({ project, busy, run }: { project: string; busy: boolean; run: Run }) {
  const { tr } = useTr()
  const [value, setValue] = useState<NewArtistValue>(EMPTY_NEW_ARTIST)
  const [onProject, setOnProject] = useState(true)
  const create = async () => {
    const err = newArtistError(value)
    if (err) { toast.error(err); return }
    const created = await run(async () => {
      const { id } = await api.createUser({ ...newArtistPayload(value), switch: false })
      if (onProject) await rolesApi.set(project, id, 'artist')
    }, tr(`${value.first.trim()} est dans le répertoire`, `${value.first.trim()} is in the directory`))
    if (created) setValue(EMPTY_NEW_ARTIST)
  }
  const ready = !!value.first.trim() && !!value.last.trim()
  return (
    <div className="card" style={{ padding: '8px 12px', display: 'flex', alignItems: 'flex-start', gap: 8 }}>
      <UserPlus size={14} strokeWidth={1.75} color="var(--ink-3)" style={{ marginTop: 6 }} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <NewArtistFields compact value={value} onChange={setValue} onSubmit={() => void create()} />
        <label style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 6, fontSize: 11, color: 'var(--ink-2)', cursor: 'pointer' }}>
          <input type="checkbox" checked={onProject} onChange={e => setOnProject(e.target.checked)} style={{ accentColor: 'var(--accent)', margin: 0 }} />
          {tr(`L'ajouter à ${project}`, `Add them to ${project}`)}
        </label>
      </div>
      <Btn sm ghost disabled={busy || !ready} onClick={() => void create()}>{tr('Créer l\'artiste', 'Create the artist')}</Btn>
    </div>
  )
}

type RowMode = 'idle' | 'rename' | 'reset' | 'remove' | 'delete'

function ArtistRow({ artist, roles, busy, run }: { artist: UserProfile; roles: RolesSummary; busy: boolean; run: Run }) {
  const { tr } = useTr()
  const [mode, setMode] = useState<RowMode>('idle')
  const [names, setNames] = useState({ first: '', last: '' })

  const id = artist.id
  const project = roles.project
  const isMe = id === roles.me.user
  const can = roles.me.can
  const member = roles.members.find(m => m.name === id)
  const mayTakeOff = !!member?.removable
  const mayDelete = can.manage_accounts && !isMe

  const act = async (call: () => Promise<unknown>, done: string) => {
    const passed = await run(call, done)
    if (passed) setMode('idle')
    return passed
  }
  const add = () => void act(() => rolesApi.set(project, id, roles.default_role), tr(`${id} est sur ${project}`, `${id} is on ${project}`))
  const takeOff = async () => {
    const passed = await act(() => rolesApi.remove(project, id), tr(`${id} n'est plus sur ${project}`, `${id} is no longer on ${project}`))
    // One who leaves no longer sees the project: FLUX opens another one.
    if (passed && isMe) window.location.reload()
  }
  const deleteAccount = () => void act(() => api.deleteUser(id, project), tr(`Profil de ${id} supprimé de FLUX`, `Profile of ${id} deleted from FLUX`))
  const rename = () => void act(() => api.renameUserByName(id, names.first.trim(), names.last.trim(), project), tr(`${id} est renommé`, `${id} is renamed`))
  const resetPassword = () => void act(() => api.resetUserPassword(id, project), tr(`Mot de passe de ${id} réinitialisé`, `Password of ${id} reset`))

  const openRename = () => {
    // Artists without a profile: their identifier is their first name.
    setNames({ first: artist.first_name || id.charAt(0) + id.slice(1).toLowerCase(), last: artist.last_name })
    setMode('rename')
  }
  const cancel = <Btn sm ghost onClick={() => setMode('idle')}>{tr('Annuler', 'Cancel')}</Btn>

  if (mode === 'rename') {
    return (
      <div style={rowStyle}>
        <RenameFields user={id} first={names.first} last={names.last} onChange={(first, last) => setNames({ first, last })} onSubmit={rename} onCancel={() => setMode('idle')} />
        <Btn sm ghost title={tr('Valider', 'Confirm')} disabled={busy || !names.first.trim()} onClick={rename}><Check size={11} /></Btn>
        <Btn sm ghost title={tr('Annuler', 'Cancel')} onClick={() => setMode('idle')}><X size={11} /></Btn>
      </div>
    )
  }
  const full = fullName(artist)
  return (
    <div style={rowStyle}>
      <span style={{ flex: 1, minWidth: 140, fontSize: 11, color: 'var(--ink-2)', display: 'flex', alignItems: 'center', gap: 6 }}>
        {full ? `${full} (${id})` : id}
        {artist.has_password && <Lock size={10} strokeWidth={1.75} color="var(--ink-4)" />}
      </span>
      {mode === 'reset' && <>
        <span style={{ fontSize: 11, ...danger }}>{tr('Réinitialiser son mot de passe ?', 'Reset their password?')}</span>
        <Btn sm ghost disabled={busy} style={danger} onClick={resetPassword}>{tr('Réinitialiser', 'Reset')}</Btn>
        {cancel}
      </>}
      {mode === 'remove' && <>
        {mayTakeOff && <Btn sm ghost disabled={busy} title={tr('Son compte et ses fichiers restent', 'Their account and files stay')} onClick={() => void takeOff()}>{tr(`Retirer de ${project}`, `Remove from ${project}`)}</Btn>}
        {mayDelete && <Btn sm ghost disabled={busy} style={danger} onClick={() => setMode('delete')}>{tr('Supprimer son profil de FLUX', 'Delete their FLUX profile')}</Btn>}
        {cancel}
      </>}
      {mode === 'delete' && <>
        <span style={{ fontSize: 11, ...danger }}>
          {tr('Définitif : son compte, ses réglages et ses flows perso sont effacés, et il quitte tous les projets. Ses fichiers dans les projets restent.', 'Permanent: their account, settings and personal flows are erased, and they leave every project. Their files in the projects stay.')}
        </span>
        <Btn sm ghost disabled={busy} style={danger} onClick={deleteAccount}>{tr(`Supprimer ${id}`, `Delete ${id}`)}</Btn>
        {cancel}
      </>}
      {mode === 'idle' && <>
        {member
          ? <span style={{ fontSize: 11, color: 'var(--ink-3)' }}>{tr('Sur le projet', 'On the project')} · {roles.labels[member.role]}</span>
          : can.manage_roles
            ? <Btn sm ghost disabled={busy} onClick={add}><UserPlus size={11} /> {tr('Ajouter au projet', 'Add to the project')}</Btn>
            : <span style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('Pas sur le projet', 'Not on the project')}</span>}
        {!isMe && can.reset_password && artist.has_password && <Btn sm ghost title={tr('Réinitialiser le mot de passe', 'Reset the password')} onClick={() => setMode('reset')}><KeyRound size={11} /></Btn>}
        {!isMe && can.rename_accounts && <Btn sm ghost title={tr('Renommer (prénom et nom)', 'Rename (first and last name)')} onClick={openRename}><Pencil size={11} /></Btn>}
        {(mayTakeOff || mayDelete) && <Btn sm ghost title={tr('Retirer du projet ou supprimer de FLUX', 'Remove from the project or delete from FLUX')} onClick={() => setMode('remove')}><Trash2 size={11} /></Btn>}
      </>}
    </div>
  )
}

const rowStyle: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 6, padding: '5px 0', borderTop: '1px solid var(--rule)' }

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
  const key = (e: React.KeyboardEvent) => { if (e.key === 'Enter') onSubmit(); if (e.key === 'Escape') onCancel() }
  return (
    <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 4 }}>
      <div style={{ display: 'flex', gap: 6 }}>
        <input autoFocus value={first} placeholder={tr('Prénom', 'First name')} onChange={e => onChange(e.target.value, last)} onKeyDown={key} style={inputStyle} />
        <input value={last} placeholder={tr('Nom (facultatif)', 'Last name (optional)')} onChange={e => onChange(first, e.target.value)} onKeyDown={key} style={inputStyle} />
      </div>
      <span style={{ fontSize: 10.5, color: 'var(--ink-3)', fontFamily: 'var(--mono)' }}>
        {preview ? `${user} → ${preview}${preview === user ? tr(' (identifiant inchangé)', ' (identifier unchanged)') : ''}` : tr('Identifiant : (prénom requis)', 'Identifier: (first name required)')}
      </span>
    </div>
  )
}

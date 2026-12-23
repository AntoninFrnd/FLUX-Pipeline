// ProjectRoles.tsx - Parametres > Projet > Artistes (ADR 0064): who is on the project, junior < artist < lead <
// supervisor. Having a role puts an artist on the project; the others do not see it.
// The backend says which roles the active user may give each artist; the UI only offers those.

import { useEffect, useState } from 'react'
import { Shield, UserPlus, X } from 'lucide-react'
import { toast } from 'sonner'
import { rolesApi, type ProjectRole, type RolesSummary } from '../../api/roles'
import { Btn, SecTitle } from '../../components/shared/ui'
import { useTr } from '../../i18n'

const HINTS: Record<ProjectRole, string> = {
  junior: 'Publie, importe, fait avancer ses tâches. Ne modifie pas les seq / shots.',
  artist: '+ archive, renomme, règle les seq / shots.',
  lead: '+ suppression définitive, environnement farm, réglages du projet, rôles junior / artist / lead, reset des mots de passe.',
  supervisor: '+ nomme les Supervisors, gère les comptes, supprime le projet.',
}

const HINTS_EN: Record<ProjectRole, string> = {
  junior: 'Publishes, imports, moves their tasks forward. Does not edit seq / shots.',
  artist: '+ archives, renames, sets up seq / shots.',
  lead: '+ permanent deletion, farm environment, project settings, junior / artist / lead roles, password resets.',
  supervisor: '+ appoints Supervisors, manages accounts, deletes the project.',
}

// `onChange`: the artists of the project changed. `version`: they changed elsewhere, read them again.
export function ProjectRoles({ project, version, onChange }: { project: string; version: number; onChange: () => void }) {
  const { tr } = useTr()
  const [data, setData] = useState<RolesSummary | null>(null)
  const [busy, setBusy] = useState(false)
  const [toRemove, setToRemove] = useState<string | null>(null)
  const refresh = () => rolesApi.get(project).then(setData).catch(e => toast.error(e instanceof Error ? e.message : String(e)))
  useEffect(() => { setData(null); setToRemove(null) }, [project])
  useEffect(() => { void refresh() }, [project, version])   // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (call: () => Promise<RolesSummary>, ok: string) => {
    setBusy(true)
    try { setData(await call()); toast.success(ok); onChange() }
    catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
    finally { setBusy(false) }
  }

  const remove = async (name: string) => {
    setToRemove(null)
    await run(() => rolesApi.remove(project, name), tr(`${name} n'est plus sur le projet`, `${name} is no longer on the project`))
    // One who leaves no longer sees the project: FLUX opens another one.
    if (name === data?.me.user) window.location.reload()
  }

  if (!data) return null
  const label = (r: ProjectRole | null) => (r ? data.labels[r] : tr('aucun', 'none'))
  return (
    <>
      <SecTitle>{tr('Artistes du projet', 'Project artists')}</SecTitle>
      <div className="card" style={{ padding: '8px 12px', fontSize: 11, color: 'var(--ink-2)', lineHeight: 1.5 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <Shield size={14} strokeWidth={1.75} color="var(--ink-3)" />
          <span style={{ flex: 1 }}>
            {tr('Ton rôle :', 'Your role:')} <b>{label(data.me.role)}</b>
            {data.created_by && <> {tr('· créé par', '· created by')} {data.created_by}</>}
            {' · '}Supervisors : {data.supervisors.length ? data.supervisors.join(', ') : tr('aucun', 'none')}
          </span>
          {data.can_claim && (
            <Btn sm ghost disabled={busy} title={tr('Le projet n\'a aucun Supervisor : tu le deviens', 'The project has no Supervisor: you become one')}
              onClick={() => void run(() => rolesApi.claim(project), tr('Tu es Supervisor du projet', 'You are the project Supervisor'))}>{tr('Devenir Supervisor', 'Become Supervisor')}</Btn>
          )}
        </div>
        <div style={{ marginTop: 4, color: 'var(--ink-4)' }}>
          {tr('Un artiste qui n\'est pas dans cette liste ne voit pas le projet.', 'An artist who is not in this list does not see the project.')} {data.note_fr}
        </div>
      </div>
      <div className="card" style={{ padding: '4px 12px' }}>
        {data.members.map(m => (
          <div key={m.name} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '5px 0', borderBottom: '1px solid var(--rule)' }}>
            <span style={{ width: 110, flexShrink: 0, fontSize: 11, color: 'var(--ink-2)' }}>{m.name}</span>
            <span style={{ flex: 1 }} />
            {m.assignable.length > 1 ? (
              <select value={m.role} disabled={busy} title={tr(HINTS[m.role], HINTS_EN[m.role])}
                onChange={e => void run(() => rolesApi.set(project, m.name, e.target.value as ProjectRole), `${m.name} : ${data.labels[e.target.value as ProjectRole]}`)}
                style={{ height: 24, fontSize: 11, background: 'var(--paper-2)', color: 'var(--ink)', border: '1px solid var(--rule-2)', borderRadius: 5 }}>
                {m.assignable.map(r => <option key={r} value={r}>{data.labels[r]}</option>)}
              </select>
            ) : (
              <span title={tr(HINTS[m.role], HINTS_EN[m.role])} style={{ fontSize: 11, color: m.listed ? 'var(--ink-2)' : 'var(--ink-4)' }}>{data.labels[m.role]}</span>
            )}
            {m.removable && (toRemove === m.name ? <>
              <Btn sm ghost disabled={busy} style={{ color: 'var(--err)' }} onClick={() => void remove(m.name)}>{tr('Retirer du projet', 'Remove from the project')}</Btn>
              <Btn sm ghost onClick={() => setToRemove(null)}>{tr('Annuler', 'Cancel')}</Btn>
            </> : (
              <Btn sm ghost disabled={busy} title={tr('Retirer du projet (son compte et ses fichiers restent)', 'Remove from the project (their account and files stay)')} onClick={() => setToRemove(m.name)}><X size={11} /></Btn>
            ))}
          </div>
        ))}
        {data.me.can.manage_roles && data.others.length > 0 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 0' }}>
            <UserPlus size={14} strokeWidth={1.75} color="var(--ink-3)" />
            <select value="" disabled={busy} onChange={e => void run(() => rolesApi.set(project, e.target.value, data.default_role), tr(`${e.target.value} est sur le projet`, `${e.target.value} is on the project`))}
              style={{ height: 24, fontSize: 11, background: 'var(--paper-2)', color: 'var(--ink)', border: '1px solid var(--rule-2)', borderRadius: 5 }}>
              <option value="" disabled>{tr('Ajouter un artiste au projet', 'Add an artist to the project')}</option>
              {data.others.map(name => <option key={name} value={name}>{name}</option>)}
            </select>
          </div>
        )}
      </div>
    </>
  )
}

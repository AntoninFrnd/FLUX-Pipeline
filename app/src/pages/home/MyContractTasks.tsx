// MyContractTasks.tsx - home "Tes tâches" for a project not served by FLUX (pipe.yaml ->
// Kitsu, PRODUCT_GOAL step 2). Contracts only: the project-wide task read
// (/entities/{p}/tasks?assignee=), assets and shots, filtered by the backend. No
// useProduction, no FLUX calendar (native only). A click opens the entity in Production.
// Retakes have no contract yet: the right column says so.

import { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { contracts } from '../../api/contracts'
import { useContractQuery } from '../../hooks/useContracts'
import { useProfile } from '../../hooks/useProfile'
import { useTr } from '../../i18n'
import { parentParam, splitKey, type Task } from '../../lib/contracts'
import { sortContractTasks } from './contractTasks'

async function loadMine(project: string, username: string): Promise<Task[]> {
  const lists = await Promise.all((['asset', 'shot'] as const).map(kind =>
    contracts.listProjectTasks(project, { kind, assignee: username }).then(r => r.tasks)))
  return sortContractTasks(lists.flat())
}

export function MyContractTasks({ project, username }: { project: string; username: string }) {
  const { tr } = useTr()
  const navigate = useNavigate()
  const profile = useProfile(project)
  const q = useContractQuery(`mytasks|${project}|${username}`, () => loadMine(project, username))
  const tasks = useMemo(() => q.data ?? [], [q.data])
  return <div style={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
    <div className="list-head">
      <div className="cap">{tr('Tes tâches', 'Your tasks')}</div>
      <span className="lbl" style={{ color: 'var(--ink-3)' }}>{tasks.length}</span>
    </div>
    <div style={{ flex: 1, overflow: 'auto' }}>
      {q.loading && <Line text={tr('Chargement…', 'Loading…')} />}
      {q.error && <Line text={`${q.error.status === 503 ? tr('Pipe injoignable', 'Pipe unreachable') : tr('Erreur', 'Error')} : ${q.error.message}`} color="var(--err)" />}
      {!q.loading && !q.error && !tasks.length && <Line text={tr(`Aucune tâche assignée à ${username} dans ${project}.`, `No task assigned to ${username} in ${project}.`)} />}
      {tasks.map(t => {
        const status = t.status ? splitKey(t.status)[1] : ''
        const chain = parentParam(t.entity)
        return <div key={`${t.entity.kind}|${chain}|${t.entity.name}|${t.id || t.name}`} className="row" role="button" tabIndex={0}
          style={{ padding: '7px 14px', gap: 10, cursor: 'pointer' }}
          onClick={() => navigate('/production', { state: { openContract: t.entity } })}>
          <span style={{ fontSize: 12, color: 'var(--ink)', minWidth: 0, flex: 1 }}>
            {chain ? <span style={{ color: 'var(--ink-3)' }}>{chain} · </span> : null}{t.entity.name} · {t.name}
          </span>
          {status && <span style={{ padding: '1px 7px', borderRadius: 4, fontSize: 11, color: 'var(--ink)', border: `1px solid ${profile.color('status', status)}` }}>
            {profile.label('status', status)}</span>}
        </div>
      })}
    </div>
  </div>
}

export function NoContractRetakes() {
  const { tr } = useTr()
  return <div style={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
    <div className="list-head"><div className="cap">{tr('Tes retakes', 'Your retakes')}</div></div>
    <Line text={tr('Les retakes ne passent pas encore par ce pipe.', 'Retakes do not go through this pipe yet.')} />
  </div>
}

function Line({ text, color }: { text: string; color?: string }) {
  return <div style={{ padding: '10px 14px', fontSize: 12, color: color || 'var(--ink-3)' }}>{text}</div>
}

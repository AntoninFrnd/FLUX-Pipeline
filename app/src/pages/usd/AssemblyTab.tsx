// AssemblyTab — which version and task of each element the assembled USD of an asset or
// a shot loads, against live. Also a page of its own (/usd-assembly), without Production.

import { useLocation } from 'react-router-dom'
import { readAssembly, type AssemblyLine } from '../../api/usdAssembly'
import { LiveVersion } from '../../components/shared/LiveVersion'
import { useContractQuery } from '../../hooks/useContracts'
import { useTr } from '../../i18n'
import { refId, type EntityRef } from '../../lib/contracts'
import { entityOfAddress, STATE_COLOR, stateWord, waitingText } from './assemblyText'

export function AssemblyPage() {
  const { tr } = useTr()
  const entity = entityOfAddress(useLocation().search)
  return <div style={{ flex: 1, overflow: 'auto', padding: 14 }}>
    {entity
      ? <>
          <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--ink)', marginBottom: 10 }}>{entity.name}</div>
          <AssemblyTab entity={entity} />
        </>
      : <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>{tr('Adresse incomplète : projet, type et nom.', 'Incomplete address: project, kind and name.')}</div>}
  </div>
}

export function AssemblyTab({ entity }: { entity: EntityRef }) {
  const { tr } = useTr()
  const assembly = useContractQuery(`assembly|${entity.project}|${refId(entity)}`, () => readAssembly(entity))

  if (assembly.error) return <div style={{ fontSize: 12, color: 'var(--err)' }}>{assembly.error.message}</div>
  if (!assembly.data) return <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>{tr('Chargement…', 'Loading…')}</div>
  const { lines, waiting } = assembly.data

  return <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxWidth: 900, fontSize: 12 }}>
    {waiting.map(line => <div key={line} style={{ color: 'var(--warn)' }}>{waitingText(tr, line)}</div>)}
    {!lines.length && !waiting.length && <div style={{ color: 'var(--ink-3)' }}>{tr('Rien de publié pour l’instant.', 'Nothing published yet.')}</div>}
    {lines.length > 0 && <div style={{ border: '1px solid var(--rule)', borderRadius: 6, overflow: 'hidden' }}>
      {lines.map(line => <Line key={line.department} entity={entity} line={line} />)}
    </div>}
  </div>
}

function Line({ entity, line }: { entity: EntityRef; line: AssemblyLine }) {
  const { tr } = useTr()
  const traits = { step: line.step, task: line.task, variant: line.variant }
  return <div style={{ borderBottom: '1px solid var(--rule)', padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 4 }}>
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.4fr 0.6fr 0.8fr', gap: 10, alignItems: 'center' }}>
      <span style={{ color: 'var(--ink)', fontWeight: 500 }}>{line.department}</span>
      <span style={{ color: 'var(--ink-3)' }}>{line.task} · {line.variant}</span>
      <span style={{ color: 'var(--ink-2)' }}>{line.version ?? '-'}</span>
      <span style={{ color: STATE_COLOR[line.state] }}>● {stateWord(tr, line.state)}</span>
    </div>
    {line.live && <LiveVersion entity={entity} traits={traits} />}
  </div>
}

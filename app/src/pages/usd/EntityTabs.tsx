// EntityTabs — the "Tâches | Assembly" switch of an asset or a shot opened in Production.
// The tasks show first; the assembly is read only once its tab is opened.

import { useState, type ReactNode } from 'react'
import { useTr } from '../../i18n'
import type { EntityRef } from '../../lib/contracts'
import { AssemblyTab } from './AssemblyTab'

export function EntityTabs({ entity, tasks }: { entity: EntityRef; tasks: ReactNode }) {
  const { tr } = useTr()
  const [tab, setTab] = useState<'tasks' | 'assembly'>('tasks')
  const button = (id: typeof tab, label: string) =>
    <button type="button" role="tab" aria-selected={tab === id} className={`btn${tab === id ? ' primary' : ''}`} onClick={() => setTab(id)}>{label}</button>

  return <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0, minWidth: 0 }}>
    <div role="tablist" style={{ display: 'flex', gap: 6, padding: '8px 12px', borderBottom: '1px solid var(--rule)' }}>
      {button('tasks', tr('Tâches', 'Tasks'))}
      {button('assembly', tr('Assemblage', 'Assembly'))}
    </div>
    {tab === 'tasks' ? tasks : <div style={{ flex: 1, overflow: 'auto', padding: 14 }}><AssemblyTab entity={entity} /></div>}
  </div>
}

// EntityTabs — the "Tâches | Assemblage" switch of an asset or a shot opened in Production.
// The assembly is read only once its tab is opened.

import type { ReactNode } from 'react'
import { PageTabs } from '../../components/shared/ui'
import { useTr } from '../../i18n'
import type { EntityRef } from '../../lib/contracts'
import { AssemblyTab } from './AssemblyTab'

export type EntityTab = 'tasks' | 'assembly'

interface Props {
  entity:       EntityRef
  tasks:        ReactNode
  tab:          EntityTab
  onTab:        (tab: EntityTab) => void
  onOpenAsset?: (name: string) => void
}

export function EntityTabs({ entity, tasks, tab, onTab, onOpenAsset }: Props) {
  const { tr } = useTr()
  const tabs = [
    { id: 'tasks' as const, label: tr('Tâches', 'Tasks') },
    { id: 'assembly' as const, label: tr('Assemblage', 'Assembly') },
  ]

  return <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0, minWidth: 0 }}>
    <div className="page-toolbar"><PageTabs value={tab} tabs={tabs} onChange={onTab} /></div>
    {tab === 'tasks' ? tasks : <div style={{ flex: 1, overflow: 'auto', padding: 14 }}><AssemblyTab entity={entity} onOpenAsset={onOpenAsset} /></div>}
  </div>
}

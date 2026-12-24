// Left column of Production: every shot and asset of the project, to go from one to another in a click.
import { ChevronDown, ChevronRight } from 'lucide-react'
import { useProfile } from '../../hooks/useProfile'
import { useSessionState } from '../../hooks/useSessionState'
import { useTr } from '../../i18n'
import type { ProductionState } from '../../types'
import type { Selection } from './Production'
import { productionRowGroups, type ProductionRowGroup } from './tableRows'

type EntityKind = 'shot' | 'asset'

export function ProductionTree({ project, state, selection, onOpen }: {
  project: string
  state: ProductionState
  selection: Selection
  onOpen: (selection: Selection) => void
}) {
  const { tr } = useTr()
  const profile = useProfile(project)
  const [closed, setClosed] = useSessionState<string[]>('prod.tree.closed', [])

  const shotGroups = productionRowGroups(state, state.shots, 'shot', [], null, state.sequences)
  const assetGroups = productionRowGroups(state, state.assets, 'asset', [], null, [], null, profile.compare('type'))

  const toggle = (id: string) => setClosed(closed.includes(id) ? closed.filter(x => x !== id) : [...closed, id])

  const branch = (kind: EntityKind, group: ProductionRowGroup) => {
    const open = !closed.includes(group.id)
    const label = kind === 'shot'
      ? group.sequence?.name ?? tr('Séquence manquante', 'Missing sequence')
      : profile.plural('type', group.assetType ?? '')

    return (
      <div key={group.id} role="group" aria-label={label}>
        <button className="tree-row tree-group" aria-expanded={open} onClick={() => toggle(group.id)}>
          {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          <span>{label}</span>
          <small>{group.entities.length}</small>
        </button>
        {open && group.entities.map(entity => {
          const active = selection.kind === kind && selection.id === entity.id
          return (
            <button key={entity.id} className={active ? 'tree-row active' : 'tree-row'} aria-current={active || undefined}
              title={entity.name} onClick={() => onOpen({ kind, id: entity.id })}>
              <span>{entity.name}</span>
            </button>
          )
        })}
      </div>
    )
  }

  return (
    <nav className="side-col production-tree" aria-label={tr('Shots et assets', 'Shots and assets')} onKeyDown={moveFocus}>
      <div className="tree-title">Shots</div>
      {shotGroups.map(group => branch('shot', group))}
      <div className="tree-title">Assets</div>
      {assetGroups.map(group => branch('asset', group))}
    </nav>
  )
}

/** Up and down arrows go from row to row, Enter opens (native on a button). */
function moveFocus(e: React.KeyboardEvent<HTMLElement>) {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
  e.preventDefault()

  const rows = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('.tree-row')]
  const current = rows.indexOf(document.activeElement as HTMLButtonElement)
  const next = e.key === 'ArrowDown' ? current + 1 : current - 1
  rows[next]?.focus()
}

// Left column of Production: every shot and asset of the project, to go from one to another in a click.
// Asset groups live here too: drop an asset on a group to file it, on its type to take it out.
import { useState, type ReactNode } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { useProfile } from '../../hooks/useProfile'
import { useSessionState } from '../../hooks/useSessionState'
import { useTr } from '../../i18n'
import type { ProductionState } from '../../types'
import type { Selection } from './Production'
import { productionRowGroups } from './tableRows'
import { trackingLocked, type TrackingEntity } from './tracking'
import { assetTreeTypes, moveToGroup } from './treeGroups'

export function ProductionTree({ project, state, setState, selection, onOpen, onEditGroup }: {
  project: string
  state: ProductionState
  setState: (patch: (previous: ProductionState) => ProductionState) => void
  selection: Selection
  onOpen: (selection: Selection) => void
  onEditGroup: (groupId: string) => void
}) {
  const { tr } = useTr()
  const profile = useProfile(project)
  const [closed, setClosed] = useSessionState<string[]>('prod.tree.closed', [])
  const [dragged, setDragged] = useState<string | null>(null)

  const toggle = (id: string) => setClosed(closed.includes(id) ? closed.filter(x => x !== id) : [...closed, id])
  const branch = (id: string) => ({ open: !closed.includes(id), onToggle: () => toggle(id) })

  const dropInto = (type: string, groupId: string | null) => {
    if (!dragged) return undefined
    return () => { setState(previous => moveToGroup(previous, dragged, type, groupId)); setDragged(null) }
  }

  const row = (kind: 'shot' | 'asset', entity: TrackingEntity) => {
    const active = selection.kind === kind && selection.id === entity.id
    return (
      <button key={entity.id} className={active ? 'tree-row active' : 'tree-row'} aria-current={active || undefined} title={entity.name}
        draggable={kind === 'asset' && !trackingLocked(state, entity)}
        onDragStart={() => setDragged(entity.id)} onDragEnd={() => setDragged(null)}
        onClick={() => onOpen({ kind, id: entity.id })}>
        <span>{entity.name}</span>
      </button>
    )
  }

  const shotGroups = productionRowGroups(state, state.shots, 'shot', [], null, state.sequences)
  const assetTypes = assetTreeTypes(state, profile.compare('type'))

  return (
    <nav className="side-col production-tree" aria-label={tr('Shots et assets', 'Shots and assets')} onKeyDown={moveFocus}>
      <div className="tree-title">Shots</div>
      {shotGroups.map(({ id, sequence, entities }) => (
        <Branch key={id} {...branch(id)} label={sequence?.name ?? tr('Séquence manquante', 'Missing sequence')} count={entities.length}>
          {entities.map(shot => row('shot', shot))}
        </Branch>
      ))}

      <div className="tree-title">Assets</div>
      {assetTypes.map(({ type, groups, loose, count }) => (
        <Branch key={type} {...branch(`type:${type}`)} label={profile.plural('type', type)} count={count} onDrop={dropInto(type, null)}>
          {groups.map(({ group, assets }) => (
            <Branch key={group.id} {...branch(group.id)} label={group.name} count={assets.length} onDrop={dropInto(type, group.id)}
              title={tr('Glisse un asset ici. Clic droit : renommer ou supprimer', 'Drop an asset here. Right-click: rename or delete')}
              onContextMenu={() => onEditGroup(group.id)}>
              {assets.map(asset => row('asset', asset))}
            </Branch>
          ))}
          {loose.map(asset => row('asset', asset))}
        </Branch>
      ))}
    </nav>
  )
}

/** A folding line of the tree with its rows. *onDrop* is set only while an asset is dragged. */
function Branch({ label, count, open, title, onToggle, onDrop, onContextMenu, children }: {
  label: string
  count: number
  open: boolean
  title?: string
  onToggle: () => void
  onDrop?: () => void
  onContextMenu?: () => void
  children: ReactNode
}) {
  const [over, setOver] = useState(false)
  const target = over && onDrop !== undefined
  return (
    <div role="group" aria-label={label}>
      <button className={target ? 'tree-row tree-group drop' : 'tree-row tree-group'} aria-expanded={open} title={title} onClick={onToggle}
        onContextMenu={e => { if (onContextMenu) { e.preventDefault(); onContextMenu() } }}
        onDragOver={e => { if (onDrop) { e.preventDefault(); setOver(true) } }}
        onDragLeave={() => setOver(false)}
        onDrop={e => { e.preventDefault(); setOver(false); onDrop?.() }}>
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        <span>{label}</span>
        <small>{count}</small>
      </button>
      {open && <div className="tree-children">{children}</div>}
    </div>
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

import { useState } from 'react'
import { createPortal } from 'react-dom'
import * as Menu from '@radix-ui/react-dropdown-menu'
import * as Dialog from '@radix-ui/react-dialog'
import { ArrowDownWideNarrow, Check, UserRound, X } from 'lucide-react'
import type { ProductionDepartment, ProductionSequence, ProductionState } from '../../types'
import { api } from '../../api/client'
import { assignDepartment, departmentHasArtist } from './taskActions'
import type { DepartmentSort } from './tableRows'
import { viewportRect } from '../../components/shared/tooltipPosition'
import { useProject } from '../../ProjectContext'
import { useTr } from '../../i18n'

export function DepartmentSortMenu({ department, sort, onSort, setState, state }: { department: ProductionDepartment; sort: DepartmentSort; onSort: (sort: DepartmentSort) => void; setState?: (patch: (prev: ProductionState) => ProductionState) => void; state?: ProductionState }) {
  const { tr } = useTr()
  const { project } = useProject()
  const [open, setOpen] = useState(false)
  const [assignOpen, setAssignOpen] = useState(false)
  const [users, setUsers] = useState<string[] | null>(null)
  const [search, setSearch] = useState('')
  const pickArtist = () => { setAssignOpen(true); setSearch(''); setUsers(null); void api.listUsers(project).then(r => setUsers(r.users)).catch(() => setUsers([])) }
  const has = (name: string) => !!state && departmentHasArtist(state, department, name)
  // Several artists per department: a click toggles that artist, the dialog stays open.
  const toggle = (name: string) => setState?.(prev => assignDepartment(prev, department, name, departmentHasArtist(prev, department, name) ? 'remove' : 'add'))
  const [anchor, setAnchor] = useState({ x: 0, y: 0 })
  const sorted = sort?.id === department.id
  return <>
    <button className="tracking-department-heading" aria-label={`Actions ${department.name}`} title={tr('Clic gauche ou droit : trier, assigner', 'Left or right click: sort, assign')} onClick={e => { setAnchor({ x: e.clientX, y: e.clientY }); setOpen(true) }} onContextMenu={e => { e.preventDefault(); setAnchor({ x: e.clientX, y: e.clientY }); setOpen(true) }}
      onKeyDown={e => { if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); const rect = viewportRect(e.currentTarget); setAnchor({ x: rect.left, y: rect.bottom }); setOpen(true) } }}>{department.name}{sorted && <ArrowDownWideNarrow size={12} />}</button>
    <Menu.Root open={open} onOpenChange={setOpen} modal={false}>{createPortal(<Menu.Trigger tabIndex={-1} aria-hidden style={{ position: 'fixed', left: anchor.x, top: anchor.y, width: 1, height: 1, opacity: 0, pointerEvents: 'none' }} />, document.body)}
      <Menu.Portal><Menu.Content className="production-context-menu" align="start" collisionPadding={10}>
        <Menu.Label className="production-menu-artist">{tr('Trier ·', 'Sort ·')} {department.name}</Menu.Label>
        {department.statuses.map(status => <Menu.Item key={status} className="production-menu-item" onSelect={() => onSort({ id: department.id, first: status })}><span className="tracking-status" data-status={status}>{status}</span>{sorted && sort.first === status && <Check size={13} />}</Menu.Item>)}
        {sort && <><Menu.Separator className="production-menu-separator" /><Menu.Item className="production-menu-item" onSelect={() => onSort(null)}>{tr('Ordre de production', 'Production order')}</Menu.Item></>}
        {setState && <><Menu.Separator className="production-menu-separator" />
          <Menu.Item className="production-menu-item" onSelect={pickArtist}><UserRound size={14} />{tr('Assigner le département', 'Assign the department')}</Menu.Item>
          <Menu.Item className="production-menu-item production-menu-delete" onSelect={() => setState?.(prev => assignDepartment(prev, department, '', 'clear'))}><X size={14} />{tr('Retirer l’assignation du département', 'Remove the department assignment')}</Menu.Item></>}
      </Menu.Content></Menu.Portal>
    </Menu.Root>
    <Dialog.Root open={assignOpen} onOpenChange={setAssignOpen}><Dialog.Portal><Dialog.Overlay className="production-dialog-overlay" /><Dialog.Content className="production-dialog">
      <div className="production-dialog-heading"><Dialog.Title>{tr('Assigner artistes ·', 'Assign artists ·')} {department.name}</Dialog.Title><Dialog.Close aria-label={tr('Fermer', 'Close')}><X size={16} /></Dialog.Close></div>
      <Dialog.Description>{tr('Toutes les tâches', 'All tasks')} {department.name}{tr('. Cliquez plusieurs artistes pour les ajouter ou les retirer. Les sous-tâches gardent leurs propres artistes.', '. Click several artists to add or remove them. Subtasks keep their own artists.')}</Dialog.Description>
      <input autoFocus aria-label={tr('Rechercher un artiste', 'Search an artist')} placeholder={tr('Rechercher un artiste…', 'Search an artist…')} value={search} onChange={e => setSearch(e.target.value)} />
      <div className="production-artist-list">{users === null ? <p>{tr('Chargement…', 'Loading…')}</p> : <>{users.filter(u => u.toLowerCase().includes(search.toLowerCase())).map(user => <button key={user} aria-pressed={has(user)} onClick={() => toggle(user)}><UserRound size={14} /><span>{user}</span>{has(user) && <Check size={14} />}</button>)}{!users.some(u => u.toLowerCase().includes(search.toLowerCase())) && <p>{tr('Aucun artiste trouvé.', 'No artist found.')}</p>}</>}</div>
    </Dialog.Content></Dialog.Portal></Dialog.Root>
  </>
}

export function SequenceEditMenu({ sequence, onEdit }: { sequence: ProductionSequence; onEdit: () => void }) {
  const { tr } = useTr()
  const [open, setOpen] = useState(false)
  const [anchor, setAnchor] = useState({ x: 0, y: 0 })
  return <>
    <span role="button" tabIndex={0} className="tracking-sequence-name" aria-label={tr(`Actions de ${sequence.name}`, `Actions of ${sequence.name}`)}
      onContextMenu={e => { e.preventDefault(); setAnchor({ x: e.clientX, y: e.clientY }); setOpen(true) }}
      onKeyDown={e => { if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) { e.preventDefault(); const rect = viewportRect(e.currentTarget); setAnchor({ x: rect.left, y: rect.bottom }); setOpen(true) } }}>{sequence.name}</span>
    <Menu.Root open={open} onOpenChange={setOpen} modal={false}>{createPortal(<Menu.Trigger tabIndex={-1} aria-hidden style={{ position: 'fixed', left: anchor.x, top: anchor.y, width: 1, height: 1, opacity: 0, pointerEvents: 'none' }} />, document.body)}
      <Menu.Portal><Menu.Content className="production-context-menu" align="start"><Menu.Label className="production-menu-artist">{sequence.name}</Menu.Label><Menu.Item className="production-menu-item" onSelect={onEdit}>{tr('Modifier', 'Edit')}</Menu.Item></Menu.Content></Menu.Portal>
    </Menu.Root>
  </>
}

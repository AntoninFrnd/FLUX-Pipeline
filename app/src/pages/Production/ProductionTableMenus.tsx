import * as Menu from '@radix-ui/react-dropdown-menu'
import { Check, ChevronDown, ChevronRight, Filter, UserRound } from 'lucide-react'
import type { ProductionDepartment, ProductionSequence } from '../../types'
import type { Selection } from './Production'
import { MenuTrigger } from './MenuTrigger'
import { showAllDepartments, toggleDepartment, visibleDepartments } from '../../lib/workProfiles'
import { openWorkProfile } from '../../components/shared/WorkProfileDialog'
import { useTr } from '../../i18n'

export type ShowFilter = { kind: 'all' } | { kind: 'mine' } | { kind: 'seq'; id: string }

// Departments: columns preset by the work profile (ADR 0043), ticked by hand here.
// `departmentPref` is the comma separated names of every mode; empty = all columns.
export function ProductionShowMenu({ filter, onChange, sequences, departments, departmentPref, onDepartmentPref, mineFirst, onMineFirst }: {
  filter: ShowFilter; onChange: (filter: ShowFilter) => void; sequences: ProductionSequence[]
  departments: ProductionDepartment[]; departmentPref: string; onDepartmentPref: (pref: string) => void
  mineFirst: boolean; onMineFirst: (on: boolean) => void
}) {
  const { tr } = useTr()
  const label = filter.kind === 'seq' ? sequences.find(s => s.id === filter.id)?.name ?? 'Seq' : filter.kind === 'mine' ? tr('Moi', 'Mine') : tr('Tout', 'All')
  const shown = visibleDepartments(departments, departmentPref)
  const partial = shown.length < departments.length
  return <Menu.Root><MenuTrigger className="tracking-show"><Filter size={13} />{tr('Afficher', 'Show')} · {label}{partial && <span className="tracking-show-count">{shown.length}/{departments.length}</span>}<ChevronDown size={12} /></MenuTrigger><Menu.Portal><Menu.Content className="production-context-menu" align="end" collisionPadding={10}>
    <Menu.Label className="production-menu-artist">{tr('Lignes', 'Rows')}</Menu.Label>
    <Menu.Item className="production-menu-item" onSelect={() => onChange({ kind: 'all' })}>{tr('Tout', 'All')}{filter.kind === 'all' && <Check size={13} />}</Menu.Item>
    <Menu.Sub><Menu.SubTrigger className="production-menu-item">Seq<ChevronRight size={13} /></Menu.SubTrigger><Menu.Portal><Menu.SubContent className="production-context-menu" sideOffset={5} collisionPadding={10}>
      {[...sequences].sort((a, b) => a.order - b.order).map(s => <Menu.Item key={s.id} className="production-menu-item" onSelect={() => onChange({ kind: 'seq', id: s.id })}>{s.name}{s.label ? ` · ${s.label}` : ''}{filter.kind === 'seq' && filter.id === s.id && <Check size={13} />}</Menu.Item>)}
      {!sequences.length && <Menu.Label className="production-menu-artist">{tr('Aucune séquence', 'No sequence')}</Menu.Label>}
    </Menu.SubContent></Menu.Portal></Menu.Sub>
    <Menu.Item className="production-menu-item" onSelect={() => onChange({ kind: 'mine' })}>{tr('Moi', 'Mine')}{filter.kind === 'mine' && <Check size={13} />}</Menu.Item>
    <Menu.Separator className="production-menu-separator" />
    <Menu.CheckboxItem className="production-menu-item" checked={mineFirst} onCheckedChange={onMineFirst} title={tr('Puis la deadline la plus proche', 'Then the nearest deadline')}>
      {tr('Mes tâches en premier', 'My tasks first')}{mineFirst && <Check size={13} />}
    </Menu.CheckboxItem>
    {departments.length > 0 && <>
      <Menu.Sub><Menu.SubTrigger className="production-menu-item">{tr('Départements', 'Departments')}{partial && <span className="tracking-show-count">{shown.length}/{departments.length}</span>}<ChevronRight size={13} /></Menu.SubTrigger><Menu.Portal><Menu.SubContent className="production-context-menu" sideOffset={5} collisionPadding={10}>
        <Menu.Item className="production-menu-item" onSelect={e => { e.preventDefault(); onDepartmentPref(showAllDepartments(departments, departmentPref)) }}>{tr('Tous', 'All')}{!partial && <Check size={13} />}</Menu.Item>
        <Menu.Separator className="production-menu-separator" />
        {departments.map(d => {
          const on = shown.includes(d)
          return <Menu.CheckboxItem key={d.id} className="production-menu-item" checked={on} disabled={on && shown.length === 1}
            onSelect={e => e.preventDefault()} onCheckedChange={() => onDepartmentPref(toggleDepartment(departments, departmentPref, d.name))}>
            {d.name}{on && <Check size={13} />}
          </Menu.CheckboxItem>
        })}
      </Menu.SubContent></Menu.Portal></Menu.Sub>
      <Menu.Separator className="production-menu-separator" />
      <Menu.Item className="production-menu-item" onSelect={openWorkProfile}><UserRound size={13} />{tr('Profil de travail…', 'Work profile…')}</Menu.Item>
    </>}
  </Menu.Content></Menu.Portal></Menu.Root>
}

export function ProductionRelatedMenu({ items, onOpen }: { items: { id: string; label: string; kind: 'asset' | 'shot'; count?: number; missing?: boolean }[]; onOpen: (selection: Selection) => void }) {
  const { tr } = useTr()
  if (!items.length) return <span className="tracking-muted">—</span>
  return <Menu.Root><MenuTrigger className="tracking-related-summary">{'{'}{items[0].label}{'}'}{items.length > 1 ? ` +${items.length - 1}…` : ''}<ChevronDown size={11} /></MenuTrigger><Menu.Portal><Menu.Content className="production-context-menu production-related-menu" align="start" collisionPadding={10}>
    {items.map(item => <Menu.Item key={item.id} disabled={item.missing} className="production-menu-item" onSelect={() => onOpen({ kind: item.kind, id: item.id })}>{item.label}{(item.count ?? 1) > 1 ? ` ×${item.count}` : ''}{item.missing ? tr(' (manquant)', ' (missing)') : ''}</Menu.Item>)}
  </Menu.Content></Menu.Portal></Menu.Root>
}

import { Fragment, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import * as Dropdown from '@radix-ui/react-dropdown-menu'
import { CreateMenu, type CreateKind } from './CreateMenu'
import { ProjectPicker } from '../../components/shared/ProjectPicker'
import { Check, ChevronDown, ChevronRight, ImagePlus, Plus, Search, Settings2, UserRound, X } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../../api/client'
import { useSettings } from '../../hooks/useSettings'
import type { ProductionDependency, ProductionPublish, ProductionState, ProductionStep, ProductionThumbnail } from '../../types'
import type { Selection } from './Production'
import { blockers, dependencyLabel, effectiveCasting, effectiveTasks, ensureTrackingTask, firstToCreate, assigneeIncludes, taskAssignedTo, trackingTaskStatus, trackingDepartments, trackingLocked } from './tracking'
import type { TrackingEntity } from './tracking'
import { CASTING_WIDTH, IDENTITY_WIDTH, TIMING_WIDTH, tableColumns } from './trackingColumns'
import { TaskStatusBadge } from './TaskStatusBadge'
import { OpenTaskContext } from './openTask'
import { EntityContextMenu } from './EntityContextMenu'
import { ShotDeadlineBadge, useShotCalendar } from './ShotDeadlineBadge'
import { DepartmentSortMenu, SequenceEditMenu } from './TrackingMenus'
import { lightThumbnail } from './entityImages'
import { productionRowGroups, type DepartmentSort, type PersonalSort } from './tableRows'
import { entityDeadline } from './taskPriority'
import { previewCandidates, previewSources, type PreviewSource } from './previewEdit'
import { usePreviewSource } from './previewSourceStore'
import { useI18n, useTr } from '../../i18n'
import { useProfile } from '../../hooks/useProfile'
import { ProductionShowMenu, ProductionRelatedMenu } from './ProductionTableMenus'
import { useProductionShow } from './useProductionShow'
import { useWorkProfile } from '../../WorkProfileContext'
import { visibleDepartments } from '../../lib/workProfiles'
import { emptyTaskSelection, pruneTaskSelection, selectProductionTask, taskSelectionKey, trackingCellTasks, type TaskActionTarget } from './taskSelection'
import { Tooltip, TooltipContent, TooltipTrigger } from '../../components/shared/ui'
import { lastVersion } from './taskPublishes'
import { entityDropTarget, useTaskDrop } from './useTaskDrop'
import './tracking.css'

interface Props {
  project: string
  mode: 'shot' | 'asset'
  state: ProductionState
  setState: (patch: (prev: ProductionState) => ProductionState) => void
  selection: Selection
  setSelection: (s: Selection) => void
  onOpenDetail: (selection: Selection, task: ProductionStep, subtask?: string, version?: string) => void
  publishesByTask: Record<string, ProductionPublish[]>
  onEdit: () => void
  onNew: (kind?: CreateKind) => void
  onSettings: () => void
  onOpenEntity: (selection: Selection) => void
  onlyEntityId?: string
  loading: boolean
}

const LS_SORT_DEADLINE_MINE = 'flux.production.sort.deadlineMine'

export function ProductionTracking({ project, mode, state, setState, selection, setSelection, onOpenDetail, publishesByTask, onEdit, onNew, onSettings, onOpenEntity, onlyEntityId, loading }: Props) {
  const [query, setQuery] = useState('')
  const { dropZone } = useTaskDrop(project)
  const [filter, setFilter] = useProductionShow(project, mode, onlyEntityId)
  const profile = useProfile(project)
  const [sort, setSort] = useState<DepartmentSort>(null)
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())
  // Retake B3: asset rows unfolded to show one row per subtask.
  // Retake B4: "Deadline + Me concerne" sort, a per-machine view preference.
  const [deadlineMine, setDeadlineMineState] = useState<boolean>(() => {
    try { return localStorage.getItem(LS_SORT_DEADLINE_MINE) === '1' } catch { return false }
  })
  const setDeadlineMine = (next: boolean) => {
    setDeadlineMineState(next)
    try { localStorage.setItem(LS_SORT_DEADLINE_MINE, next ? '1' : '0') } catch { /* storage blocked */ }
  }
  const [previewSource, setPreviewSource] = usePreviewSource()
  const { t } = useI18n()
  const { tr } = useTr()
  const openTask = useContext(OpenTaskContext)
  const [taskSelection, setTaskSelection] = useState(emptyTaskSelection)
  // Shift + press and drag across badges adds every crossed task to the selection.
  const dragSelect = useRef<{ moved: boolean; start: string; base: string[] } | null>(null)
  useEffect(() => {
    const stop = () => { if (dragSelect.current) setTimeout(() => { dragSelect.current = null }, 0) }
    window.addEventListener('mouseup', stop)
    return () => window.removeEventListener('mouseup', stop)
  }, [])
  // New 100% baseline is 90% of the original interface. Old saved zoom is retired.
  const [zoom, setZoom] = useState(1)
  const scrollRef = useRef<HTMLDivElement>(null)
  const [tableRoom, setTableRoom] = useState<number | null>(null)
  useEffect(() => {
    if (!scrollRef.current) return
    const observer = new ResizeObserver(([entry]) => setTableRoom(entry.contentRect.width))
    observer.observe(scrollRef.current)
    return () => observer.disconnect()
  }, [])
  const { settings } = useSettings()
  const username = settings?.username ?? ''
  const calendar = useShotCalendar(project, mode === 'shot' || deadlineMine)
  const { prefs: workPrefs, setPref: setWorkPref } = useWorkProfile()
  // Every department of the mode (dependencies, Show menu) vs. the columns ticked in Show.
  const allDepartments = useMemo(() => trackingDepartments(state, mode), [state, mode])
  const departments = useMemo(() => visibleDepartments(allDepartments, workPrefs.productionDepartments), [allDepartments, workPrefs.productionDepartments])
  const changeZoom = (next: number) => setZoom(Math.round(Math.max(0.65, Math.min(1.4, next)) * 100) / 100)
  useEffect(() => {
    const node = scrollRef.current
    if (!node) return
    const wheel = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return
      e.preventDefault()
      setZoom(prev => Math.round(Math.max(0.65, Math.min(1.4, prev + (e.deltaY < 0 ? 0.05 : -0.05))) * 100) / 100)
    }
    node.addEventListener('wheel', wheel, { passive: false })
    return () => node.removeEventListener('wheel', wheel)
  }, [])
  const entities: TrackingEntity[] = useMemo(() => {
    const list = mode === 'shot' ? state.shots : state.assets
    const search = query.trim().toLowerCase()
    return list.filter(e => {
      if (onlyEntityId && e.id !== onlyEntityId) return false
      if (e.id === openTask?.entityId) return true
      if (filter.kind === 'mine' && !effectiveTasks(state, e).some(t => taskAssignedTo(e, t, username))) return false
      if (filter.kind === 'seq') {
        if ('seq_id' in e ? e.seq_id !== filter.id : !state.shots.some(sh => sh.seq_id === filter.id && effectiveCasting(state, sh).some(l => l.id === e.id))) return false
      }
      const parent = 'seq_id' in e ? state.sequences.find(s => s.id === e.seq_id)?.name ?? '' : e.type
      const related = 'seq_id' in e ? effectiveCasting(state, e).map(l => state.assets.find(a => a.id === l.id)?.name ?? l.ref).join(' ') : ''
      return `${parent} ${e.name} ${'label' in e ? e.label ?? '' : ''} ${related}`.toLowerCase().includes(search)
    }).sort((a, b) => {
      const parentOrder = (e: TrackingEntity) => 'seq_id' in e ? state.sequences.find(s => s.id === e.seq_id)?.order ?? 0 : 0
      return parentOrder(a) - parentOrder(b) || a.order - b.order || a.name.localeCompare(b.name, undefined, { numeric: true })
    })
  }, [state, mode, query, filter, username, onlyEntityId, openTask?.entityId])
  const personal: PersonalSort | null = deadlineMine ? {
    mine: e => effectiveTasks(state, e).some(task => taskAssignedTo(e, task, username)),
    deadline: e => entityDeadline('seq_id' in e ? state.sequences.find(s => s.id === e.seq_id)?.name ?? '' : '', e.name, calendar.items),
  } : null
  const groups = productionRowGroups(state, entities, mode, departments, sort, mode === 'shot' && filter.kind === 'all' && !query && !onlyEntityId ? state.sequences : [], personal, profile.compare('type'))
  const toggleGroup = (id: string) => setCollapsed(prev => { const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next })
  const assetGroupLabel = (cls: string) => profile.plural('type', cls)
  const visibleTargets: TaskActionTarget[] = groups.filter(group => !collapsed.has(group.id)).flatMap(group => group.entities.flatMap(entity =>
    departments.flatMap((dep, columnOrder) => trackingCellTasks(state, entity, dep, filter.kind === 'mine', username).map(task => ({
      entity, task, departmentId: dep.id, columnOrder, statuses: dep.statuses, status: trackingTaskStatus(entity, task, dep),
    }))),
  ))
  const visibleKeys = visibleTargets.map(taskSelectionKey)
  // Grid position of every visible task (row = entity, column = department) for rectangle drag selection.
  const entityRows = new Map<string, number>()
  visibleTargets.forEach(target => { if (!entityRows.has(target.entity.id)) entityRows.set(target.entity.id, entityRows.size) })
  const dragTo = (key: string) => {
    const drag = dragSelect.current
    if (!drag) return
    drag.moved = true
    const cell = (k: string) => { const t = visibleTargets.find(target => taskSelectionKey(target) === k); return t ? { r: entityRows.get(t.entity.id) ?? 0, c: t.columnOrder ?? 0 } : null }
    const a = cell(drag.start), b = cell(key)
    if (!a || !b) return
    const inside = visibleTargets.filter(t => {
      const r = entityRows.get(t.entity.id) ?? 0, c = t.columnOrder ?? 0
      return r >= Math.min(a.r, b.r) && r <= Math.max(a.r, b.r) && c >= Math.min(a.c, b.c) && c <= Math.max(a.c, b.c)
    }).map(taskSelectionKey)
    setTaskSelection({ keys: [...new Set([...drag.base, ...inside])], anchor: key })
  }
  const visibleSignature = JSON.stringify(visibleKeys)
  useEffect(() => { setTaskSelection(prev => pruneTaskSelection(prev, visibleKeys)) }, [visibleSignature])
  const selectedKeys = new Set(taskSelection.keys)
  const selectedTargets = [...new Map(visibleTargets.filter(target => selectedKeys.has(taskSelectionKey(target))).map(target => [taskSelectionKey(target), target])).values()]
  const { timing, casting, minWidth } = tableColumns(tableRoom && tableRoom / zoom, departments.length, mode === 'shot')
  const otherColumns = Number(timing) + Number(casting)
  const columnCount = 1 + otherColumns + departments.length
  const selectEntity = (entity: TrackingEntity): Selection => ({ kind: 'seq_id' in entity ? 'shot' : 'asset', id: entity.id })
  const isOpen = (entity: TrackingEntity, task: ProductionStep, subtask = '') =>
    openTask?.entityId === entity.id && openTask.taskName === task.name && openTask.subtask === subtask
  /** A click opens the task under its row, a second click closes it. */
  // The status of the open task keeps its own click: it changes the status. The arrow of the row closes.
  const showTask = (entity: TrackingEntity, task: ProductionStep, subtask?: string) => {
    setState(prev => ensureTrackingTask(prev, entity.id, task))
    onOpenDetail(selectEntity(entity), task, subtask)
  }
  /** The task the arrow of a row opens: mine first, else the first one of the table. */
  const taskToOpen = (entity: TrackingEntity): ProductionStep | undefined => {
    const tasks = departments.flatMap(dep => trackingCellTasks(state, entity, dep, false, username))
    return tasks.find(task => assigneeIncludes(entity.step_details?.[task.name]?.assignee, username)) ?? tasks[0]
  }
  const patchThumbnail = (entityId: string, thumbnail: ProductionThumbnail) => setState(prev => ({
    ...prev, shots: prev.shots.map(e => e.id === entityId ? { ...e, thumbnail } : e), assets: prev.assets.map(e => e.id === entityId ? { ...e, thumbnail } : e),
  }))
  const first = firstToCreate(state, mode)
  const beginCreate = (kind: CreateKind) => {
    const seq = filter.kind === 'seq' ? state.sequences.find(s => s.id === filter.id) : selection.kind === 'seq' ? state.sequences.find(s => s.id === selection.id) : state.sequences[0]
    setSelection(mode === 'shot' && seq ? { kind: 'seq', id: seq.id } : { kind: 'none' })
    onNew(kind)
  }
  return <div className="production-tracking">
    {!onlyEntityId && <div className="tracking-toolbar">
      <ProjectPicker width={170} />
      <label className="tracking-search"><Search size={14} /><input aria-label={tr('Rechercher dans la production', 'Search the production')} placeholder={mode === 'shot' ? tr('Rechercher un shot, un asset...', 'Search a shot, an asset...') : tr('Rechercher un asset...', 'Search an asset...')} value={query} onChange={e => setQuery(e.target.value)} /></label>
      <div className="tracking-spacer" />
      <ProductionShowMenu filter={filter} onChange={setFilter} sequences={state.sequences}
        departments={allDepartments} departmentPref={workPrefs.productionDepartments} onDepartmentPref={v => setWorkPref('productionDepartments', v)} mineFirst={deadlineMine} onMineFirst={setDeadlineMine} />
      <button className="tracking-icon-button" onClick={onSettings} title={tr('Paramètres de la production', 'Production settings')} aria-label={tr('Paramètres de la production', 'Production settings')}><Settings2 size={14} /></button>
      <CreateMenu mode={mode} hasSequences={state.sequences.length > 0} onCreate={beginCreate} />
    </div>}
    <div ref={scrollRef} className="tracking-scroll" tabIndex={0} aria-label={tr('Tableau de suivi de production', 'Production tracking table')} onKeyDown={e => {
      if (e.key === 'Escape' && e.currentTarget.contains(e.target as Node)) { setTaskSelection(emptyTaskSelection()); return }
      if (e.target !== e.currentTarget || (!e.ctrlKey && !e.metaKey)) return
      if (['+', '=', '-', '0'].includes(e.key)) { e.preventDefault(); changeZoom(e.key === '0' ? 1 : zoom + (e.key === '-' ? -0.1 : 0.1)) }
    }}>
      <table className="tracking-table" style={{ zoom, minWidth }}>
        {/* Fixed layout: Shot / Timing / Casting keep their width, the departments share the rest. */}
        <colgroup><col style={{ width: IDENTITY_WIDTH }} />{timing && <col style={{ width: TIMING_WIDTH }} />}{casting && <col style={{ width: CASTING_WIDTH }} />}{departments.map(d => <col key={d.id} />)}</colgroup>
        <thead><tr><th className="tracking-identity">{mode === 'shot' ? 'Shot' : 'Asset'}</th>{timing && <th>Timing</th>}{casting && <th>{mode === 'shot' ? 'Casting' : tr('Shots liés', 'Linked shots')}</th>}{departments.map(d => <th key={d.id} className="tracking-department-column"><DepartmentSortMenu department={d} sort={sort} onSort={setSort} setState={setState} state={state} /></th>)}</tr></thead>
        {groups.map((group, index) => <tbody key={group.id} className="tracking-sequence-block">
          {mode === 'asset' && <>
            {index > 0 && <tr className="tracking-sequence-gap" aria-hidden><td colSpan={columnCount} /></tr>}
            <tr className="tracking-sequence-heading"><td colSpan={columnCount}><div className="tracking-sequence-bar">
              <button aria-label={`${collapsed.has(group.id) ? t('prod.table.expand') : t('prod.table.collapse')} ${assetGroupLabel(group.assetType ?? '')}`} aria-expanded={!collapsed.has(group.id)} onClick={() => toggleGroup(group.id)}>{collapsed.has(group.id) ? <ChevronRight size={14} /> : <ChevronDown size={14} />}</button>
              <strong className="tracking-asset-class">{assetGroupLabel(group.assetType ?? '')}</strong>
              <span className="tracking-sequence-count">{group.entities.length} {group.entities.length > 1 ? 'assets' : 'asset'}</span>
            </div></td></tr>
          </>}
          {mode === 'shot' && <>
            {index > 0 && <tr className="tracking-sequence-gap" aria-hidden><td colSpan={columnCount} /></tr>}
            <tr className="tracking-sequence-heading"><td colSpan={columnCount}><div className="tracking-sequence-bar">
              <button aria-label={`${collapsed.has(group.id) ? t('prod.table.expand') : t('prod.table.collapse')} ${group.sequence?.name ?? tr('Séquence manquante', 'Missing sequence')}`} aria-expanded={!collapsed.has(group.id)} onClick={() => toggleGroup(group.id)}>{collapsed.has(group.id) ? <ChevronRight size={14} /> : <ChevronDown size={14} />}</button>
              {group.sequence ? <SequenceEditMenu sequence={group.sequence} onEdit={() => { setSelection({ kind: 'seq', id: group.sequence!.id }); onEdit() }} /> : <span>{tr('Séquence manquante', 'Missing sequence')}</span>}
              {group.sequence?.label && <span className="tracking-muted">{group.sequence.label}</span>}<span className="tracking-sequence-count">{group.entities.length} {group.entities.length > 1 ? 'shots' : 'shot'}</span>
            </div></td></tr>
          </>}
          {(!collapsed.has(group.id) || group.entities.some(entity => entity.id === openTask?.entityId)) && group.entities.map(entity => {
          const isShot = 'seq_id' in entity
          const isSelected = (selection.kind === 'asset' || selection.kind === 'shot') && selection.id === entity.id
          const links = isShot ? effectiveCasting(state, entity) : []
          const linkedShots = !isShot ? state.shots.filter(sh => effectiveCasting(state, sh).some(l => l.id === entity.id)) : []
          const relatedItems = isShot ? links.map(link => { const asset = state.assets.find(a => a.id === link.id); return { id: link.id, label: asset?.name ?? link.ref, kind: 'asset' as const, count: link.count, missing: !asset } }) : linkedShots.map(sh => ({ id: sh.id, label: `${state.sequences.find(s => s.id === sh.seq_id)?.name}/${sh.name}`, kind: 'shot' as const }))
          const subRows = isShot ? [] : subtaskRows(state, entity, departments, filter.kind === 'mine', username)
          const expanded = openTask?.entityId === entity.id
          const entryTask = taskToOpen(entity)
          const openSubtask = expanded && subRows.find(row => isOpen(entity, row.task, row.subtask))
          const panelRow = expanded && openTask.panel && <TaskPanelRow key="panel" columns={columnCount} zoom={zoom}>{openTask.panel}</TaskPanelRow>
          const dropOn = (task?: ProductionStep, subtask = '') => dropZone(entityDropTarget(state, entity, task, subtask))
          return <Fragment key={entity.id}><tr {...dropOn()} data-selected={isSelected || undefined} data-open={(panelRow && !openSubtask) ? true : undefined}>
            <td className="tracking-identity"><div className="tracking-name-cell">
              <button className="tracking-row-expand" disabled={!expanded && !entryTask} aria-expanded={expanded}
                aria-label={`${expanded ? t('prod.table.collapse') : t('prod.table.expand')} ${entity.name}`}
                title={expanded ? tr('Refermer', 'Close') : entryTask ? tr('Ouvrir', 'Open') : tr('Pas encore de tâche', 'No task yet')}
                onClick={() => { if (expanded) openTask?.close(); else if (entryTask) showTask(entity, entryTask) }}>
                {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>
              <Thumbnail key={`${project}:${entity.id}`} project={project} entity={entity} locked={trackingLocked(state, entity)} onChange={thumbnail => patchThumbnail(entity.id, thumbnail)}
                previewMenu={isShot ? { sources: previewSources(previewCandidates(state, entity)), current: previewSource, onPick: setPreviewSource, title: t('prod.preview.source'), hint: t('prod.preview.sourceHint') } : undefined} />
              <div className="tracking-name">
                {!isShot && <span className="tracking-parent">{entity.type}</span>}
                <EntityContextMenu project={project} state={state} entity={entity} setState={setState} setSelection={setSelection} onEdit={onEdit} publishesByTask={publishesByTask} onOpenVersion={(task, version) => onOpenDetail(selectEntity(entity), task, undefined, version)} />
                {isShot && <div className="tracking-label-row">{entity.label && <span className="tracking-label" title={entity.label}>{entity.label}</span>}<ShotDeadlineBadge state={state} shot={entity} calendar={calendar} /></div>}
              </div>
            </div></td>
            {timing && <td className="tracking-timing">{isShot && entity.frame_start != null && entity.frame_end != null ? <><span>{entity.frame_start}–{entity.frame_end}</span><small>{entity.frame_end - entity.frame_start + 1} f</small></> : <span className="tracking-muted">—</span>}</td>}
            {casting && <td className="tracking-relations"><ProductionRelatedMenu items={relatedItems} onOpen={onOpenEntity} /></td>}
            {departments.map(dep => {
              const visible = trackingCellTasks(state, entity, dep, filter.kind === 'mine', username)
              const blocked = blockers(state, entity, dep, allDepartments)
              return <td key={dep.id} {...dropOn(visible.length === 1 ? visible[0] : undefined)} className="tracking-status-cell" onClick={event => {
                if (!event.currentTarget.contains(event.target as Node) || (event.target as HTMLElement).closest('button')) return
                const additive = event.ctrlKey || event.metaKey
                if (!additive && !event.shiftKey) setTaskSelection(emptyTaskSelection())
                else if (visible.length === 1) setTaskSelection(prev => selectProductionTask(prev, visibleTargets, taskSelectionKey({ entity, task: visible[0] }), additive, event.shiftKey))
              }}><div className="tracking-task-badges">{visible.map(task => {
                const status = trackingTaskStatus(entity, task, dep)
                const editable = !trackingLocked(state, entity) || entity.steps.some(own => own.name === task.name)
                const version = lastVersion(publishesByTask[`${entity.id}|${task.id}`])
                const taskKey = taskSelectionKey({ entity, task })
                const taskSelected = selectedKeys.has(taskKey)
                return <div key={task.name} {...dropOn(task)} className="tracking-task-slot" data-task-selected={taskSelected || undefined} data-open={isOpen(entity, task) || undefined}
                  onMouseDownCapture={event => { if (event.button === 0 && event.shiftKey) { event.preventDefault(); dragSelect.current = { moved: false, start: taskKey, base: taskSelection.keys } } }}
                  onMouseEnter={() => dragTo(taskKey)}>
                  <div className="tracking-task-meta">{visible.length > 1 && <span className="tracking-muted">{task.name}</span>}
                    {status && blocked.length > 0 && <Tooltip scale={0.9 * zoom}><TooltipTrigger asChild><button className="tracking-need" aria-label={`${tr('Dépendances requises :', 'Required dependencies:')} ${blocked.join(', ')}`}><span className="tracking-need-label">NEED {blocked[0]}</span>{new Set(blocked).size > 1 && <span>+{new Set(blocked).size - 1}</span>}</button></TooltipTrigger><TooltipContent>{[...new Set(blocked)].map(label => <div key={label}>{label}</div>)}</TooltipContent></Tooltip>}
                  </div>
                  <TaskStatusBadge project={project} state={state} setState={setState} entity={entity} task={task} status={status} statuses={dep.statuses}
                  tooltipScale={0.9 * zoom}
                  actionTargets={taskSelected ? selectedTargets : undefined}
                  selectionControl={{ label: `${tr('Sélection de', 'Selection of')} ${entity.name} · ${task.name}`, selected: taskSelected, onClick: event => {
                    const additive = event.ctrlKey || event.metaKey
                    if (dragSelect.current?.moved) return
                    if (additive || event.shiftKey) setTaskSelection(prev => selectProductionTask(prev, visibleTargets, taskKey, additive, event.shiftKey))
                    else setTaskSelection(emptyTaskSelection())
                  } }}
                  onContextTask={() => { if (!taskSelected) setTaskSelection({ keys: [taskKey], anchor: taskKey }) }}
                  onClick={editable && !isOpen(entity, task) ? () => showTask(entity, task) : undefined} />
                  <div className="tracking-task-artist">{taskAssignedTo(entity, task, username) && <UserRound size={12} className="tracking-assigned-user" aria-label={tr('Cette tâche t’est assignée', 'This task is assigned to you')} />}{version && <span title={tr('Dernière version publiée', 'Last published version')}>{version}</span>}</div>
                </div>
              })}</div></td>
            })}
          </tr>
          {!openSubtask && panelRow}
          {expanded && subRows.map(row => {
            const editable = !trackingLocked(state, entity) || entity.steps.some(own => own.name === row.task.name)
            return <Fragment key={`${entity.id}|${row.task.name}|${row.subtask}`}><tr {...dropOn(row.task, row.subtask)} className="tracking-subtask-row" data-open={(panelRow && row === openSubtask) ? true : undefined}>
              <td className="tracking-identity"><div className="tracking-subtask-name"><span className="tracking-muted">{row.task.name}</span><span>{row.subtask}</span></div></td>
              {otherColumns > 0 && <td colSpan={otherColumns} />}
              {departments.map(dep => <td key={dep.id} className="tracking-status-cell">{dep.id === row.departmentId &&
                <div className="tracking-task-badges"><div className="tracking-task-slot" data-open={isOpen(entity, row.task, row.subtask) || undefined}>
                  <TaskStatusBadge project={project} state={state} setState={setState} entity={entity} task={row.task} subtask={row.subtask}
                    statuses={dep.statuses} tooltipScale={0.9 * zoom}
                    onClick={editable && row !== openSubtask ? () => showTask(entity, row.task, row.subtask) : undefined} />
                  <div className="tracking-task-artist">{assigneeIncludes(entity.step_details?.[`${row.task.name}|${row.subtask}`]?.assignee, username) && <UserRound size={12} className="tracking-assigned-user" aria-label={tr('Cette sous-tâche t’est assignée', 'This subtask is assigned to you')} />}</div>
                </div></div>}</td>)}
            </tr>{row === openSubtask && panelRow}</Fragment>
          })}
          </Fragment>
        })}</tbody>)}
      </table>
      {!entities.length && <div className="tracking-empty">
        {loading ? <strong>{tr('Chargement...', 'Loading...')}</strong>
          : first ? <>
            <strong>{tr(...FIRST_STEP[first].title)}</strong>
            <span>{tr(...FIRST_STEP[first].hint)}</span>
            <button onClick={() => beginCreate(first)}><Plus size={13} /> {tr(...FIRST_STEP[first].button)}</button>
          </> : <>
            <strong>{tr('Aucun résultat', 'No result')}</strong>
            <span>{filter.kind === 'mine' ? tr('Aucune tâche ne t’est assignée.', 'No task is assigned to you.') : tr('Modifie la recherche ou le filtre Afficher.', 'Change the search or the Show filter.')}</span>
          </>}
      </div>}
    </div>
    {selectedTargets.length > 0 && <div className="tracking-footer">{tr(`${selectedTargets.length} sélectionnée(s) · clic droit pour agir, Échap pour effacer`, `${selectedTargets.length} selected · right-click to act, Esc to clear`)}</div>}
  </div>
}

/** What the row of the open task grows into, as wide as the view whatever the scroll and the zoom of the table. */
function TaskPanelRow({ columns, zoom, children }: { columns: number; zoom: number; children: React.ReactNode }) {
  const row = useRef<HTMLTableRowElement>(null)
  const reveal = () => { row.current?.scrollIntoView({ block: 'nearest' }) }
  useEffect(reveal, [])
  // Its full height is only known once it has grown.
  return <tr ref={row} className="tracking-panel-row" onAnimationEnd={reveal}><td colSpan={columns}><div style={{ zoom: 1 / zoom }}>{children}</div></td></tr>
}

/** What an empty page says, [fr, en], by the thing to create first. */
const FIRST_STEP: Record<'asset' | 'seq' | 'shot', Record<'title' | 'hint' | 'button', [string, string]>> = {
  asset: {
    title: ['Aucun asset pour le moment', 'No asset yet'],
    hint: ['Commence par ton premier asset : un personnage, un décor ou un accessoire.', 'Start with your first asset: a character, a set or a prop.'],
    button: ['Créer un asset', 'Create an asset'],
  },
  seq: {
    title: ['Aucune séquence pour le moment', 'No sequence yet'],
    hint: ['Commence par ta première séquence, puis ajoutes-y des shots.', 'Start with your first sequence, then add shots to it.'],
    button: ['Créer une séquence', 'Create a sequence'],
  },
  shot: {
    title: ['Aucun shot pour le moment', 'No shot yet'],
    hint: ['Ajoute le premier shot de ta séquence.', 'Add the first shot of your sequence.'],
    button: ['Créer un shot', 'Create a shot'],
  },
}

/** Retake B3: one row per subtask (known subtasks + reviewed ones), under the column of its task. */
function subtaskRows(state: ProductionState, entity: TrackingEntity, departments: ReturnType<typeof trackingDepartments>, mine: boolean, username: string) {
  const rows: Array<{ task: ProductionStep; subtask: string; departmentId: string }> = []
  for (const dep of departments) for (const task of trackingCellTasks(state, entity, dep, mine, username)) {
    const prefix = `${task.name}|`
    const fromDetails = Object.keys(entity.step_details ?? {}).filter(k => k.startsWith(prefix)).map(k => k.slice(prefix.length))
    const seen = new Set<string>()
    for (const sub of [...task.known_tasks, ...fromDetails]) {
      if (!sub || seen.has(sub)) continue
      seen.add(sub)
      rows.push({ task, subtask: sub, departmentId: dep.id })
    }
  }
  return rows
}

interface PreviewMenu {
  sources: Array<{ id: PreviewSource; label: string }>
  current: PreviewSource
  onPick: (source: PreviewSource) => void
  title: string
  hint: string
}

function Thumbnail({ project, entity, locked, onChange, previewMenu }: { project: string; entity: TrackingEntity; locked: boolean; onChange: (thumbnail: ProductionThumbnail) => void; previewMenu?: PreviewMenu }) {
  const { tr } = useTr()
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const [broken, setBroken] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const thumb = entity.thumbnail
  useEffect(() => setBroken(false), [thumb?.file, thumb?.rel_path])
  const upload = async (file?: File) => {
    if (!file || busy || locked) return
    if (!/\.(png|jpe?g|webp|gif|avif|bmp)$/i.test(file.name)) { toast.error(tr('Choisis une image PNG, JPEG, WebP, GIF, AVIF ou BMP', 'Choose a PNG, JPEG, WebP, GIF, AVIF or BMP image')); return }
    setBusy(true)
    try {
      const rel_path = `_production/thumbnails/${entity.id}`
      const result = await api.depositRef(project, rel_path, await lightThumbnail(file))
      onChange({ rel_path, file: `${result.version}${result.ext}` })
    } catch (e) { toast.error(e instanceof Error ? e.message : tr('Import de miniature impossible', 'Could not import the thumbnail')) }
    finally { setBusy(false); if (input.current) input.current.value = '' }
  }
  const baseTitle = locked ? tr('Shot ou séquence verrouillé', 'Shot or sequence locked') : busy ? tr('Import en cours…', 'Importing…') : tr('Choisir ou glisser une miniature', 'Choose or drop a thumbnail')
  return <div className="tracking-thumbnail" onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); void upload(e.dataTransfer.files[0]) }}
    onContextMenu={previewMenu ? e => { e.preventDefault(); e.stopPropagation(); setMenu({ x: e.clientX, y: e.clientY }) } : undefined}>
    <button disabled={busy || locked} aria-label={`${tr('Miniature de', 'Thumbnail of')} ${entity.name}`} title={previewMenu ? `${baseTitle}\n${previewMenu.hint}` : baseTitle} onClick={() => input.current?.click()}>
      {thumb && !broken ? <img src={api.refFileUrl(project, thumb.rel_path, thumb.file)} alt={entity.name} loading="lazy" onError={() => setBroken(true)} /> : <ImagePlus size={18} />}
    </button><input ref={input} type="file" accept=".png,.jpg,.jpeg,.webp,.gif,.avif,.bmp" hidden onChange={e => void upload(e.target.files?.[0])} />
    {previewMenu && menu && <Dropdown.Root open onOpenChange={open => { if (!open) setMenu(null) }} modal={false}>
      {createPortal(<Dropdown.Trigger tabIndex={-1} aria-hidden style={{ position: 'fixed', left: menu.x, top: menu.y, width: 1, height: 1, opacity: 0, pointerEvents: 'none' }} />, document.body)}
      <Dropdown.Portal><Dropdown.Content className="production-context-menu" align="start" collisionPadding={10}>
        <Dropdown.Label className="production-menu-artist">{previewMenu.title}</Dropdown.Label>
        {previewMenu.sources.map(option => <Dropdown.Item key={option.id} className="production-menu-item" onSelect={() => previewMenu.onPick(option.id)}>
          <span className="tracking-preview-check">{previewMenu.current === option.id && <Check size={12} />}</span>{option.label}
        </Dropdown.Item>)}
      </Dropdown.Content></Dropdown.Portal>
    </Dropdown.Root>}
  </div>
}

export function DependencySettings({ state, entity, onChange }: { state: ProductionState; entity: TrackingEntity; onChange: (deps: ProductionDependency[]) => void }) {
  const { tr } = useTr()
  const [target, setTarget] = useState('')
  const [task, setTask] = useState('')
  const targets = [...state.assets, ...state.shots].filter(e => e.id !== entity.id)
  const targetEntity = targets.find(e => e.id === target)
  return <fieldset disabled={trackingLocked(state, entity)} className="tracking-dependency-editor" aria-label={tr('Relations de production', 'Production relations')}>
    <strong>{tr('Dépendances de', 'Dependencies of')} {entity.name}</strong>
    {(entity.dependencies ?? []).map((d, i) => <span key={`${d.entity_id}:${d.step}:${i}`}>{dependencyLabel(state, d)}<button aria-label={`${tr('Retirer', 'Remove')} ${dependencyLabel(state, d)}`} onClick={() => onChange((entity.dependencies ?? []).filter((_, n) => n !== i))}><X size={12} /></button></span>)}
    <select aria-label={tr('Entité requise', 'Required entity')} value={target} onChange={e => { setTarget(e.target.value); setTask('') }}><option value="">{tr('Choisir un asset ou shot', 'Choose an asset or shot')}</option>{targets.map(e => <option key={e.id} value={e.id}>{dependencyLabel(state, { entity_id: e.id })}</option>)}</select>
    <select aria-label={tr('Tâche requise', 'Required task')} value={task} onChange={e => setTask(e.target.value)}><option value="">{tr('Toutes les tâches', 'All tasks')}</option>{targetEntity && effectiveTasks(state, targetEntity).map(t => <option key={t.id}>{t.name}</option>)}</select>
    <button disabled={!target} onClick={() => { if (!(entity.dependencies ?? []).some(d => d.entity_id === target && (d.step ?? '') === task)) onChange([...(entity.dependencies ?? []), { entity_id: target, ...(task ? { task } : {}) }]); setTarget(''); setTask('') }}>{tr('Ajouter', 'Add')}</button>
  </fieldset>
}

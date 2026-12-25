// MenuSpec — Houdini-style tabbed spec panel.
//
// Tab layout:  [Tasks | <entity · task N> | <entity · task · subtask K> | …]
//
// - The first tab is always "Tasks" and shows the CURRENTLY SELECTED entity's
//   (asset / shot / sequence) task chips. It is the only tab bound to the
//   selection.
// - A click on a task header opens a Task tab. A click on a subtask node
//   opens a Subtask tab. Both carry their own entityId and survive selection
//   changes — you can browse a different entity without losing them.
// - Each non-root tab has a pin (persisted per project on this machine) and
//   a close button. Pinned tabs come back after a restart.
//
// The entityId in a tab refers to an asset id, a shot id, or a sequence id;
// resolveEntity() looks it up across all three lists. TaskDetail is
// asset-centric — for shots and seqs we shim class/name so the component
// stays untouched.

import { useEffect, useMemo, useRef, useState } from 'react'
import { readSession, writeSession } from '../../hooks/useSessionState'
import { Pin, X } from 'lucide-react'
import { api } from '../../api/client'
import { useProject } from '../../ProjectContext'
import { useTaskPanelPlace } from '../../hooks/useTaskPanelPlace'
import { useProfile } from '../../hooks/useProfile'
import { useTr } from '../../i18n'
import type {
  ProductionAsset as Asset, ProductionPublish, ProductionSequence,
  ProductionShot, ProductionState, ProductionStep, ProductionStepDetail,
} from '../../types'
import { TaskDetail } from './TaskDetail'
import { OpenTaskContext, type OpenTask } from './openTask'
import { TaskStatusBadge } from './TaskStatusBadge'
import { sendToRetake } from './taskActions'
import { detailStatus, taskMatchesDepartment, trackingDepartments, trackingTaskStatus } from './tracking'
import type { Selection } from './Production'
import { ResizableColumn } from '../../components/shared/ResizableColumn'

interface Props {
  state:              ProductionState
  setState:           (patch: (prev: ProductionState) => ProductionState) => void
  selection:          Selection
  publishesByTask:    Record<string, ProductionPublish[]>
  main:               React.ReactNode
  workspaceMode?:     'asset' | 'shot'
  timeline?:          React.ReactNode
  settingsPane?:      React.ReactNode
  entityView:         (entityId: string) => React.ReactNode | null
  loading?:           boolean
  initialOpen?:       { step: string; task?: string; version?: string } | null
  onInitialOpenApplied?: () => void
}

type ResolvedEntity =
  | { kind: 'asset'; entity: Asset }
  | { kind: 'shot';  entity: ProductionShot; seq: ProductionSequence | null }
  | { kind: 'seq';   entity: ProductionSequence }

type Tab =
  | { key: string; kind: 'root' }
  | { key: string; kind: 'timeline' }
  | { key: string; kind: 'settings' }
  | { key: string; kind: 'assets' }                                        // anchored to selection (shot/seq only)
  | { key: string; kind: 'entityRoot'; entityId: string }                  // free-floating tasks-landing for a specific entity

interface PinnedRef {
  kind:    'entityRoot'
  entityId: string
}

// A task no longer opens a tab (2026-11-06): one light panel beside the current view.
interface TaskPanelRef {
  entityId: string
  taskId:   string
  subtask:  string | null
  version?: string
}

const ROOT_TAB:   Tab = { key: 'root',   kind: 'root' }
const ASSETS_TAB: Tab = { key: 'assets', kind: 'assets' }

// A publish belongs to *task* when its parsed task slot matches (reconcile parses the
// ADR 0097 name: a value has no '_', so the slot never drifts).
function publishMatchesSubtask(p: ProductionPublish, task: string): boolean {
  return (p.task || '') === task
}
const entityRootKey = (entityId: string) => `entityRoot:${entityId}`

const pinLsKey = (project: string) => `flux.production.pinned.${project}`

function readPinned(project: string): PinnedRef[] {
  if (!project) return []
  try {
    const raw = localStorage.getItem(pinLsKey(project))
    if (!raw) return []
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed
      .map((x: unknown): PinnedRef | null => {
        const p = x as PinnedRef & { assetId?: string }
        if (!p) return null
        const id = p.entityId ?? p.assetId
        if (typeof id !== 'string') return null
        // Pins of old task tabs are dropped: tasks open in the panel now.
        return p.kind === 'entityRoot' ? { kind: 'entityRoot', entityId: id } : null
      })
      .filter((x): x is PinnedRef => x !== null)
  } catch { return [] }
}
function writePinned(project: string, list: PinnedRef[]) {
  if (!project) return
  try { localStorage.setItem(pinLsKey(project), JSON.stringify(list)) } catch { /* blocked */ }
}

// Resolve an id to its concrete entity (asset / shot / seq).
function resolveEntity(state: ProductionState, id: string): ResolvedEntity | null {
  const a = state.assets.find(x => x.id === id)
  if (a) return { kind: 'asset', entity: a }
  const sh = state.shots.find(x => x.id === id)
  if (sh) return { kind: 'shot', entity: sh, seq: state.sequences.find(q => q.id === sh.seq_id) ?? null }
  const sq = state.sequences.find(x => x.id === id)
  if (sq) return { kind: 'seq', entity: sq }
  return null
}

// Adapt a resolved entity into the Asset-shape TaskDetail understands.
function toAssetShim(res: ResolvedEntity): Asset {
  if (res.kind === 'asset') return res.entity
  if (res.kind === 'shot') {
    const s = res.entity
    return {
      id: s.id,
      type: res.seq?.name ?? '',
      name:  s.name,
      group_id: null,
      order: s.order,
      origin: s.origin,
      steps: s.steps,
      step_details: s.step_details ?? {},
    }
  }
  const s = res.entity
  return {
    id: s.id,
    type: 'SEQ',
    name:  s.name,
    group_id: null,
    order: s.order,
    origin: s.origin,
    steps: s.steps,
    step_details: s.step_details ?? {},
  }
}

type SpecSnapshot = { tabs: Tab[]; activeKey: string; entityId: string | undefined; panel?: TaskPanelRef | null }
const specSessionKey = (project: string) => `prod.specTabs:${project}`

export function MenuSpec({ state, setState, selection, publishesByTask, loading, initialOpen, onInitialOpenApplied, main, timeline, workspaceMode, settingsPane, entityView }: Props) {
  const { tr } = useTr()
  const { project } = useProject()

  // Session snapshot (U3): open tabs come back when returning to Production.
  const snap = useRef(project ? readSession<SpecSnapshot>(specSessionKey(project)) : undefined).current
  // A snapshot taken before the panel can still hold task tabs: they are ignored.
  const [tabs, setTabs]           = useState<Tab[]>(() => (snap?.tabs ?? [ROOT_TAB]).filter(tab => !['task', 'subtask'].includes(tab.kind)))
  const [activeKey, setActiveKey] = useState<string>(snap?.activeKey ?? 'root')
  const [panelPlace] = useTaskPanelPlace()
  const [taskPanel, setTaskPanel] = useState<TaskPanelRef | null>(snap?.panel ?? null)
  const previousTab = useRef(activeKey)
  useEffect(() => {
    if (previousTab.current === activeKey) return
    previousTab.current = activeKey
    window.dispatchEvent(new Event('flux:production-tab-change'))
  }, [activeKey])
  const lastEntityRef = useRef<string | undefined>(snap?.entityId)
  const skipPinRestoreRef = useRef(Boolean(snap))
  const previousMode = useRef(workspaceMode)
  useEffect(() => {
    if (previousMode.current === workspaceMode) return
    previousMode.current = workspaceMode
    setActiveKey('root')
    setTaskPanel(null)
  }, [workspaceMode])

  const selectedRes: ResolvedEntity | null = useMemo(() => {
    if (selection.kind === 'asset' || selection.kind === 'shot' || selection.kind === 'seq') {
      return resolveEntity(state, selection.id)
    }
    return null
  }, [selection, state])

  // Anchored tabs (root, assets) are not stored — they are prepended at render
  // time from the current selection. Only free-floating tabs (task/subtask/
  // entityRoot) live in state; those get culled unless pinned when the
  // selection changes.
  useEffect(() => {
    if (!project) return
    const id = selectedRes?.entity.id
    // Store not loaded yet (selection set, entity unresolved) or same entity: keep tabs.
    if (id === undefined && selection.kind !== 'none') return
    if (id === lastEntityRef.current) return
    lastEntityRef.current = id
    if (main) return
    const pinnedKeys = new Set(readPinned(project).map(refToKey))
    setTabs(prev => {
      const kept = prev.filter(tab => tab.kind === 'root' || pinnedKeys.has(tab.key))
      if (kept.length === prev.length) return prev
      if (!kept.some(x => x.key === activeKey)) setActiveKey('root')
      return kept
    })
  }, [selectedRes?.entity.id])   // eslint-disable-line react-hooks/exhaustive-deps

  const showAssetsTab = !main && (selectedRes?.kind === 'shot' || selectedRes?.kind === 'seq')
  const displayedTabs: Tab[] = useMemo(() => {
    const others = tabs.filter(t => t.kind !== 'root' && t.kind !== 'assets' && t.kind !== 'timeline')
    if (main) return [ROOT_TAB, ...(timeline ? [{ key: 'timeline', kind: 'timeline' as const }] : []), ...others]
    return showAssetsTab ? [ROOT_TAB, ASSETS_TAB, ...others] : [ROOT_TAB, ...others]
  }, [tabs, showAssetsTab, main, timeline])

  // If the active tab is 'assets' but the selection loses shot/seq context,
  // fall back to root so the strip stays consistent.
  useEffect(() => {
    if ((activeKey === 'assets' && !showAssetsTab) || (activeKey === 'timeline' && !timeline)) setActiveKey('root')
  }, [showAssetsTab, activeKey, timeline])

  // Restore pinned tabs when the active project changes.
  useEffect(() => {
    if (!project) { setTabs([]); setActiveKey('root'); return }
    if (skipPinRestoreRef.current) { skipPinRestoreRef.current = false; return }   // session snapshot wins
    const pins = readPinned(project)
    setTabs(pins.map((p): Tab => ({ key: entityRootKey(p.entityId), kind: 'entityRoot', entityId: p.entityId })))
    setActiveKey('root')
    setTaskPanel(null)
  }, [project])

  useEffect(() => {
    if (project) writeSession<SpecSnapshot>(specSessionKey(project), { tabs, activeKey, entityId: lastEntityRef.current, panel: taskPanel })
  }, [project, tabs, activeKey, taskPanel, selectedRes?.entity.id])

  // Garbage-collect tabs pointing at a removed entity/task.
  //
  // CRITICAL: never run against a not-yet-loaded store. On (re)mount the parent
  // starts at an EMPTY_STATE with loading=false for one commit before its fetch
  // flips loading→true; this child effect fires first, so without this guard it
  // would "resolve" every pinned entity as missing and rewrite localStorage to
  // [] — silently wiping valid pins on every visit to the Production tab. An
  // empty store means "not loaded" (a genuinely empty project has nothing to GC
  // anyway), so we skip entirely rather than prune.
  useEffect(() => {
    if (loading) return
    const hasData = state.assets.length > 0 || state.shots.length > 0 || state.sequences.length > 0
    if (!hasData) return
    setTabs(prev => {
      const kept = prev.filter(tab => {
        if (tab.kind === 'root' || tab.kind === 'assets' || tab.kind === 'timeline' || tab.kind === 'settings') return true
        return !!resolveEntity(state, tab.entityId)
      })
      if (kept.length !== prev.length) {
        if (project) {
          writePinned(project, readPinned(project).filter(p => !!resolveEntity(state, p.entityId)))
        }
        if (!kept.some(x => x.key === activeKey)) setActiveKey('root')
      }
      return kept
    })
  }, [state, project, loading])   // eslint-disable-line react-hooks/exhaustive-deps

  // Consume external deep-link (fav row click) — asset-only for now.
  useEffect(() => {
    if (!initialOpen) return
    if (initialOpen.step === 'SETTINGS') {
      setTabs(prev => prev.some(t => t.kind === 'settings') ? prev : [...prev, { key: 'settings', kind: 'settings' }])
      setActiveKey('settings'); onInitialOpenApplied?.(); return
    }
    if (!selectedRes) return
    if (initialOpen.step === 'ENTITY') {
      openEntityRootTab(selectedRes.entity.id)
      onInitialOpenApplied?.()
      return
    }
    const target = selectedRes.entity.steps.find(x => x.name === initialOpen.step)
    if (!target) return
    setTaskPanel({ entityId: selectedRes.entity.id, taskId: target.id, subtask: initialOpen.task ?? null, version: initialOpen.version })
    onInitialOpenApplied?.()
  }, [initialOpen, selectedRes])   // eslint-disable-line react-hooks/exhaustive-deps

  // Tab management helpers
  const openEntityRootTab = (entityId: string) => {
    const key = entityRootKey(entityId)
    setTabs(prev => (prev.some(x => x.key === key) ? prev : [...prev, { key, kind: 'entityRoot', entityId }]))
    setActiveKey(key)
  }
  const closeTab = (key: string) => {
    setTabs(prev => {
      const next = prev.filter(x => x.key !== key)
      if (activeKey === key) {
        const idx = prev.findIndex(x => x.key === key)
        const fallback = next[Math.max(0, idx - 1)]?.key ?? 'root'
        setActiveKey(fallback)
      }
      return next
    })
    if (project) writePinned(project, readPinned(project).filter(p => refToKey(p) !== key))
  }
  const reorderTab = (fromKey: string, toKey: string) => {
    if (fromKey === toKey) return
    setTabs(prev => {
      const from = prev.findIndex(x => x.key === fromKey)
      const to   = prev.findIndex(x => x.key === toKey)
      if (from < 0 || to < 0) return prev
      const src = prev[from]
      if (src.kind === 'root' || src.kind === 'assets' || src.kind === 'timeline' || src.kind === 'settings') return prev
      const next = prev.slice()
      next.splice(from, 1)
      const insertAt = Math.max(1, next.findIndex(x => x.key === toKey))
      next.splice(insertAt, 0, src)
      return next
    })
  }

  const isPinned = (key: string): boolean => {
    if (!project) return false
    return readPinned(project).some(p => refToKey(p) === key)
  }
  const togglePin = (tab: Tab) => {
    if (!project || tab.kind === 'root' || tab.kind === 'assets' || tab.kind === 'timeline' || tab.kind === 'settings') return
    const cur = readPinned(project)
    const ref: PinnedRef = { kind: 'entityRoot', entityId: tab.entityId }
    const key = refToKey(ref)
    const next = cur.some(p => refToKey(p) === key)
      ? cur.filter(p => refToKey(p) !== key)
      : [...cur, ref]
    writePinned(project, next)
    setTabs(prev => [...prev])
  }

  const active = displayedTabs.find(x => x.key === activeKey) ?? ROOT_TAB

  const openTask = (): { row: OpenTask; outside: React.ReactNode } | null => {
    // An entity or a task removed meanwhile simply closes the panel.
    const res = taskPanel && resolveEntity(state, taskPanel.entityId)
    const task = res?.entity.steps.find(step => step.id === taskPanel?.taskId)
    if (!taskPanel || !res || !task) return null

    const shim = toAssetShim(res)
    const subtask = taskPanel.subtask ?? ''
    const detailKey = subtask ? `${task.name}|${subtask}` : task.name
    const bucket = publishesByTask[`${res.entity.id}|${task.id}`] || []
    const department = trackingDepartments(state, res.kind === 'asset' ? 'asset' : 'shot').find(d => taskMatchesDepartment(task, d))
    const thumbnail = res.kind === 'seq' ? undefined : res.entity.thumbnail
    const close = () => setTaskPanel(null)
    // The tables have no row for a sequence: its panel stays under the view.
    const inTable = panelPlace === 'row' && res.kind !== 'seq'
    const panel = (
      <TaskDetail
        key={`${res.entity.id}|${task.id}|${subtask}|${taskPanel.version ?? ''}`}
        asset={shim} task={task}
        entityKind={res.kind}
        taskLabel={[department?.name ?? task.name, subtask].filter(Boolean).join(' · ')}
        header={inTable ? null : <TaskStatusBadge project={project || ''} state={state} setState={setState} entity={res.entity} task={task} subtask={subtask}
          statuses={department?.statuses} status={panelStatus(shim, task, department, subtask)} />}
        fallbackImage={thumbnail && project ? api.refFileUrl(project, thumbnail.rel_path, thumbnail.file) : ''}
        subtaskFilter={taskPanel.subtask}
        detailKey={detailKey}
        publishes={subtask ? bucket.filter(p => publishMatchesSubtask(p, subtask)) : bucket}
        initialVersion={taskPanel.version}
        onClose={close}
        onPatchTask={patch => patchEntityTask(setState, res, task.id, patch)}
        onPatchDetail={patch => patchEntityDetail(setState, res, detailKey, patch)}
        onRetake={() => setState(prev => sendToRetake(prev, res.entity, task, subtask, department?.statuses))}
      />
    )
    return {
      row: { entityId: res.entity.id, taskName: task.name, subtask, panel: inTable ? panel : null, close },
      outside: inTable ? null : panel,
    }
  }
  const opened = openTask()

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: panelPlace === 'right' ? 'row' : 'column', minHeight: 0, minWidth: 0 }}>
      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0, minWidth: 0 }}>
      {/* One tab alone says nothing: the bar shows from the second one. */}
      {displayedTabs.length > 1 && <div className="page-toolbar" style={{ flexWrap: 'nowrap', overflowX: 'auto', overflowY: 'hidden' }}>
      <div role="tablist" className="page-tabs" style={{ minWidth: 0, flex: 1 }} aria-label={tr('Onglets de production', 'Production tabs')}>
        {displayedTabs.map(tab => (
          <TabChip
            key={tab.key}
            tab={tab}
            entityTable={Boolean(entityView)}
            rootLabel={main ? tr('Tableau', 'Table') : undefined}
            state={state}
            selectedRes={selectedRes}
            active={tab.key === activeKey}
            pinned={isPinned(tab.key)}
            onSelect={() => setActiveKey(tab.key)}
            onClose={() => closeTab(tab.key)}
            onTogglePin={() => togglePin(tab)}
            onReorder={(fromKey, toKey) => reorderTab(fromKey, toKey)}
          />
        ))}
      </div>
      </div>}

      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0, minWidth: 0 }}>
      <div style={{ display: active.kind === 'root' ? 'flex' : 'none', flex: 1, minHeight: 0, minWidth: 0, flexDirection: 'column' }}>
        <OpenTaskContext.Provider value={active.kind === 'root' && opened ? opened.row : null}>{main}</OpenTaskContext.Provider>
      </div>
      {timeline && <div style={{ display: active.kind === 'timeline' ? 'flex' : 'none', flex: 1, minHeight: 0, minWidth: 0, flexDirection: 'column' }}>{timeline}</div>}
      {active.kind === 'assets' && selectedRes && (selectedRes.kind === 'shot' || selectedRes.kind === 'seq') && (
        <AssetsLanding
          state={state}
          entity={selectedRes.entity as ProductionShot | ProductionSequence}
          entityKind={selectedRes.kind}
          seqOfShot={selectedRes.kind === 'shot' ? selectedRes.seq : null}
          onOpenAsset={(assetId) => openEntityRootTab(assetId)}
        />
      )}
      {displayedTabs.some(tab => tab.kind === 'settings') && <div style={{ display: active.kind === 'settings' ? 'flex' : 'none', flex: 1, minHeight: 0, minWidth: 0, flexDirection: 'column' }}>{settingsPane}</div>}
      {active.kind === 'entityRoot' && (() => {
        const res = resolveEntity(state, active.entityId)
        const view = res && entityView(active.entityId)
        if (!view) return <div style={_hint}>{tr('Entité introuvable', 'Entity not found')}</div>
        return <OpenTaskContext.Provider value={opened?.row ?? null}>{view}</OpenTaskContext.Provider>
      })()}
      </div>
      </div>
      {opened?.outside && (panelPlace === 'right'
        ? <ResizableColumn id="taskPanel" side="right" start="clamp(370px, 30%, 440px)" min={370} className="task-side">{opened.outside}</ResizableColumn>
        : opened.outside)}
    </div>
  )
}

// ── tab chip ────────────────────────────────────────────────────────────────
function TabChip({ tab, state, selectedRes, active, pinned, onSelect, onClose, onTogglePin, onReorder, rootLabel, entityTable }: {
  entityTable?:   boolean
  rootLabel?:     string
  tab:            Tab
  state:          ProductionState
  selectedRes:    ResolvedEntity | null
  active:         boolean
  pinned:         boolean
  onSelect:       () => void
  onClose:        () => void
  onTogglePin:    () => void
  onReorder:      (fromKey: string, toKey: string) => void
}) {
  const { tr } = useTr()
  const { label, sub } = useMemo(() => {
    if (tab.kind === 'settings') return { label: tr('Paramètres', 'Settings'), sub: '' }
    if (tab.kind === 'timeline') return { label: 'Timeline', sub: '' }
    if (tab.kind === 'root') {
      if (rootLabel) return { label: rootLabel, sub: '' }
      if (!selectedRes) return { label: tr('Tâches', 'Tasks'), sub: '' }
      const shim = toAssetShim(selectedRes)
      return {
        label: `${shim.type}${shim.type ? ' · ' : ''}${shim.name}`, sub: '',
      }
    }
    if (tab.kind === 'assets') {
      const n = selectedRes && (selectedRes.kind === 'shot' || selectedRes.kind === 'seq')
        ? (selectedRes.entity.assets?.length ?? 0) : 0
      return { label: tr(`ASSETS LIÉS · ${n}`, `LINKED ASSETS · ${n}`), sub: '' }
    }
    if (tab.kind === 'entityRoot') {
      const res = resolveEntity(state, tab.entityId)
      const shim = res ? toAssetShim(res) : null
      return {
        label: shim ? `${shim.type}${shim.type ? ' · ' : ''}${shim.name}` : '—',
        sub: entityTable && res && res.kind !== 'seq' ? res.kind : 'tasks',
      }
    }
    return { label: '—', sub: '' }
  }, [tab, state, selectedRes, rootLabel, entityTable])

  const ofEntity = tab.kind !== 'root' && tab.kind !== 'assets' && tab.kind !== 'timeline' && tab.kind !== 'settings'
  const closable = ofEntity || tab.kind === 'settings'
  const [dragOver, setDragOver] = useState(false)

  return (
    <div
      role="tab"
      className={dragOver ? 'page-tab drop' : 'page-tab'}
      aria-selected={active}
      tabIndex={0}
      onKeyDown={e => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onSelect() } }}
      onClick={onSelect}
      draggable={ofEntity}
      onDragStart={e => {
        if (!ofEntity) return
        e.dataTransfer.effectAllowed = 'move'
        e.dataTransfer.setData('text/flux-tab-key', tab.key)
      }}
      onDragOver={e => {
        if (!e.dataTransfer.types.includes('text/flux-tab-key')) return
        if (!ofEntity) return
        e.preventDefault(); e.dataTransfer.dropEffect = 'move'
        setDragOver(true)
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={e => {
        setDragOver(false)
        const from = e.dataTransfer.getData('text/flux-tab-key')
        if (from && from !== tab.key && ofEntity) {
          e.preventDefault(); e.stopPropagation()
          onReorder(from, tab.key)
        }
      }}
      title={label + (sub ? ` · ${sub}` : '')}
    >
      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', flex: '1 1 auto', minWidth: 0 }}>
        {label}{sub ? ` · ${sub}` : ''}
      </span>
      {ofEntity && (
        <button type="button" className={pinned ? 'on' : ''}
          onClick={e => { e.stopPropagation(); onTogglePin() }}
          title={pinned ? tr('Désépingler', 'Unpin') : tr('Épingler', 'Pin')}
        >
          <Pin size={10} strokeWidth={2} fill={pinned ? 'currentColor' : 'none'} />
        </button>
      )}
      {closable && (
        <button type="button" onClick={e => { e.stopPropagation(); onClose() }} title={tr('Fermer', 'Close')}>
          <X size={11} strokeWidth={2} />
        </button>
      )}
    </div>
  )
}

// ── assets landing (for shot/seq: chips grouped by category) ────────────────
function AssetsLanding({ state, entity, entityKind, seqOfShot, onOpenAsset }: {
  state:       ProductionState
  entity:      ProductionShot | ProductionSequence
  entityKind:  'shot' | 'seq'
  seqOfShot:   ProductionSequence | null
  onOpenAsset: (assetId: string) => void
}) {
  // For a shot with inherit_assets, present the seq's assets as inherited.
  const { tr } = useTr()
  const own = entity.assets ?? []
  const inherited = useMemo(() => {
    if (entityKind !== 'shot') return []
    const s = entity as ProductionShot
    if (!s.inherit_assets || !seqOfShot) return []
    const ownIds = new Set(own.map(x => x.id))
    return (seqOfShot.assets ?? []).filter(x => !ownIds.has(x.id))
  }, [entityKind, entity, seqOfShot, own])

  const buckets = useMemo(() => {
    // Merge own + inherited (tagged) into a class → items map.
    const m = new Map<string, Array<{ asset: Asset; inherited: boolean }>>()
    const push = (id: string, inh: boolean) => {
      const a = state.assets.find(x => x.id === id)
      if (!a) return
      const cls = a.type
      const arr = m.get(cls) ?? []
      arr.push({ asset: a, inherited: inh })
      m.set(cls, arr)
    }
    for (const l of own) push(l.id, false)
    for (const l of inherited) push(l.id, true)
    for (const arr of m.values()) arr.sort((a, b) => a.asset.name.localeCompare(b.asset.name))
    return m
  }, [own, inherited, state.assets])

  const { project } = useProject()
  const profile = useProfile(project)

  const total = own.length + inherited.length
  if (total === 0) {
    return (
      <div style={{ flex: 1, overflowY: 'auto', padding: '18px 20px', color: 'var(--ink-4)', fontSize: 11 }}>
        {tr('Aucun asset lié à ce', 'No asset linked to this')} {entityKind === 'shot' ? 'shot' : 'seq'}{tr('. Ajoute-en depuis le menu Modifier.', '. Add some from the Edit menu.')}
      </div>
    )
  }

  return (
    <div style={{ flex: 1, overflowY: 'auto', padding: '14px 18px' }}>
      {[...buckets.entries()].map(([cls, arr]) => {
        const color = profile.color('type', cls)
        return (
          <div key={cls} style={{ marginBottom: 14 }}>
            <div style={{
              display: 'inline-flex', alignItems: 'center', gap: 6, marginBottom: 8,
              padding: '3px 10px', borderRadius: 5,
              background: color, color: 'var(--paper)',
              fontFamily: 'var(--mono)', fontSize: 10.5, letterSpacing: '0.08em',
            }}>
              <span style={{ width: 5, height: 5, borderRadius: '50%', background: 'var(--paper)' }} />
              {cls}
              <span style={{ opacity: 0.75 }}>· {arr.length}</span>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
              {arr.map(({ asset, inherited: inh }) => (
                <button
                  key={asset.id}
                  onClick={() => onOpenAsset(asset.id)}
                  title={inh ? tr(`${asset.type}/${asset.name} (hérité de ${seqOfShot?.name ?? 'seq'})`, `${asset.type} / ${asset.name} (inherited from ${seqOfShot?.name ?? 'seq'})`) : `${asset.type}/${asset.name}`}
                  style={{
                    display: 'inline-flex', alignItems: 'center', gap: 6,
                    padding: '7px 14px', borderRadius: 10,
                    background: color, color: 'var(--paper)',
                    border: `1px ${inh ? 'dashed' : 'solid'} ${color}`,
                    opacity: inh ? 0.8 : 1,
                    fontFamily: 'var(--sans)', fontSize: 12, fontWeight: 600,
                    cursor: 'pointer',
                    boxShadow: '0 2px 6px rgba(0,0,0,0.3), inset 0 1px 0 rgba(255,255,255,0.15)',
                    transition: 'transform 0.12s',
                  }}
                  onMouseEnter={e => (e.currentTarget.style.transform = 'scale(1.04)')}
                  onMouseLeave={e => (e.currentTarget.style.transform = 'scale(1)')}
                >
                  {asset.name}
                  {inh && (
                    <span style={{
                      fontSize: 10, padding: '1px 5px', borderRadius: 3,
                      background: 'rgba(0,0,0,0.25)', letterSpacing: '0.05em',
                    }}>{tr('hérité', 'inherited')}</span>
                  )}
                </button>
              ))}
            </div>
          </div>
        )
      })}
    </div>
  )
}

// Status shown for a task or a subtask of the panel; undefined lets the badge read the task itself.
function panelStatus(shim: ReturnType<typeof toAssetShim>, task: ProductionStep, department: ReturnType<typeof trackingDepartments>[number] | undefined, subtask: string): string | undefined {
  if (!department) return undefined
  if (!subtask) return trackingTaskStatus(shim, task, department)
  const detail = shim.step_details?.[`${task.name}|${subtask}`]
  if (detail?.status === '') return ''
  const started = department.fixed || detail?.status || (detail?.completion ?? 0) > 0
  return started ? detailStatus(detail) : ''
}

// ── helpers ──────────────────────────────────────────────────────────────────
function refToKey(p: PinnedRef): string {
  return entityRootKey(p.entityId)
}

function patchEntityTask(
  setState: (patch: (prev: ProductionState) => ProductionState) => void,
  res: ResolvedEntity, taskId: string, patch: Partial<ProductionStep>,
) {
  setState(prev => {
    const mapTasks = (tasks: ProductionStep[]) => tasks.map(x => x.id === taskId ? { ...x, ...patch } : x)
    if (res.kind === 'asset') {
      return { ...prev, assets: prev.assets.map(a => a.id === res.entity.id ? { ...a, steps: mapTasks(a.steps) } : a) }
    }
    if (res.kind === 'shot') {
      return { ...prev, shots: prev.shots.map(s => s.id === res.entity.id ? { ...s, steps: mapTasks(s.steps) } : s) }
    }
    return { ...prev, sequences: prev.sequences.map(s => s.id === res.entity.id ? { ...s, steps: mapTasks(s.steps) } : s) }
  })
}

function patchEntityDetail(
  setState: (patch: (prev: ProductionState) => ProductionState) => void,
  res: ResolvedEntity, key: string, patch: Partial<ProductionStepDetail>,
) {
  setState(prev => {
    const merge = (details: Record<string, ProductionStepDetail> | undefined) => ({
      ...(details || {}),
      [key]: { ...(details?.[key] || {}), ...patch },
    })
    if (res.kind === 'asset') {
      return { ...prev, assets: prev.assets.map(a => a.id === res.entity.id ? { ...a, step_details: merge(a.step_details) } : a) }
    }
    if (res.kind === 'shot') {
      return { ...prev, shots: prev.shots.map(s => s.id === res.entity.id ? { ...s, step_details: merge(s.step_details) } : s) }
    }
    return { ...prev, sequences: prev.sequences.map(s => s.id === res.entity.id ? { ...s, step_details: merge(s.step_details) } : s) }
  })
}

const _hint: React.CSSProperties = {
  flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center',
  color: 'var(--ink-4)', fontSize: 11,
}

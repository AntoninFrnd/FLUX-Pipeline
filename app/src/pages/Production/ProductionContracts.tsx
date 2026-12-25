// Production for a project NOT served by the FLUX backend (pipe.yaml -> Kitsu..., PRODUCT_GOAL
// step 2). Built only on the front contracts brick (hooks/useContracts.ts): no useProduction,
// no production.json, no route native to FLUX. The one write is the live version lock.
// Shows what the contracts carry today: entities (assets by class, shots by sequence),
// description, tasks (steps, status, assignees) and, when a FLUX folder exists, the
// published versions of a task's step (Locations stays native, PRODUCT_GOAL §4).

import { useMemo, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import { useLocation } from 'react-router-dom'
import { LiveVersion } from '../../components/shared/LiveVersion'
import { useEntities, useTasks, useVersions, type ContractError } from '../../hooks/useContracts'
import { useProfile } from '../../hooks/useProfile'
import { useTr } from '../../i18n'
import { makeRef, parentParam, refId, sameRef, type Entity, type EntityRef, type Task } from '../../lib/contracts'
import type { PipeInfo } from '../../types'
import { EntityTabs, type EntityTab } from '../usd/EntityTabs'
import { description, groupAssets, groupShots, providerName, taskStatus, taskSteps } from './contractView'
import { ResizableColumn } from '../../components/shared/ResizableColumn'

type Mode = 'asset' | 'shot'

export function ProductionContracts({ project, pipe }: { project: string; pipe: PipeInfo | null }) {
  const { tr } = useTr()
  const profile = useProfile(project)
  // Home "Tes tâches" opens an entity with navigate('/production', { state: { openContract: ref } }).
  const opened = (useLocation().state as { openContract?: EntityRef } | null)?.openContract ?? null
  const [mode, setMode] = useState<Mode>(() => opened ? (opened.kind === 'entity:asset' ? 'asset' : 'shot')
    : localStorage.getItem('flux.production.mode') === 'asset' ? 'asset' : 'shot')
  const [selected, setSelected] = useState<EntityRef | null>(opened)
  const [entityTab, setEntityTab] = useState<EntityTab>('tasks')
  const assets = useEntities(mode === 'asset' ? project : null, 'asset')
  const sequences = useEntities(mode === 'shot' ? project : null, 'sequence')
  const shots = useEntities(mode === 'shot' ? project : null, 'shot')

  const assetGroups = useMemo(() => groupAssets(assets.data ?? [], profile.compare('type')), [assets.data, profile])
  const shotGroups = useMemo(() => groupShots(sequences.data ?? [], shots.data ?? []), [sequences.data, shots.data])
  const loading = mode === 'asset' ? assets.loading : sequences.loading || shots.loading
  const error = mode === 'asset' ? assets.error : sequences.error ?? shots.error
  const reload = () => { assets.reload(); sequences.reload(); shots.reload() }
  const switchMode = (m: Mode) => { setMode(m); setSelected(null); localStorage.setItem('flux.production.mode', m) }
  const selectedEntity = useMemo(() => {
    const all = [...(assets.data ?? []), ...(sequences.data ?? []), ...(shots.data ?? [])]
    return all.find(e => sameRef(e.ref, selected)) ?? null
  }, [assets.data, sequences.data, shots.data, selected])

  const openAsset = (name: string) => {
    if (mode !== 'asset') switchMode('asset')
    setSelected(makeRef(project, 'asset', name))
  }
  // A sequence has tasks but no USD of its own.
  const hasAssembly = selectedEntity !== null && selectedEntity.ref.kind !== 'entity:sequence'
  const detail = <div style={{ flex: 1, minWidth: 0, overflow: 'auto', padding: 14 }}>
    {selectedEntity ? <EntityDetail key={refId(selectedEntity.ref)} entity={selectedEntity} project={project} />
      : <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>{tr('Choisis une entité à gauche.', 'Pick an entity on the left.')}</div>}
  </div>

  return <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0, minWidth: 0, zoom: 0.9 }}>
    <PipeBanner pipe={pipe} />
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '8px 12px', borderBottom: '1px solid var(--rule)' }}>
      {(['shot', 'asset'] as Mode[]).map(m => <button key={m} className={`btn${mode === m ? ' primary' : ''}`} onClick={() => switchMode(m)}>
        {profile.plural('entity', m)}
      </button>)}
      <div style={{ flex: 1 }} />
      {loading && <span style={{ fontSize: 11, color: 'var(--ink-3)' }}>{tr('Chargement…', 'Loading…')}</span>}
      <button className="btn" onClick={reload} title={tr('Relire le pipe', 'Read the pipe again')} aria-label={tr('Relire', 'Reload')}><RefreshCw size={13} /></button>
    </div>
    <div style={{ flex: 1, display: 'flex', minHeight: 0 }}>
      <ResizableColumn id="contractList" side="left" start={340} min={200} style={{ overflow: 'auto', padding: '6px 0' }}>
        {error && <ErrorLine error={error} />}
        {!error && !loading && (mode === 'asset' ? assetGroups.length === 0 : shotGroups.length === 0) &&
          <div style={{ padding: '8px 12px', fontSize: 12, color: 'var(--ink-3)' }}>{tr('Rien dans ce projet.', 'Nothing in this project.')}</div>}
        {mode === 'asset' && assetGroups.map(g => <Group key={g.type || '_'} title={g.type ? profile.plural('type', g.type) : tr('Sans classe', 'No class')}
          color={g.type ? profile.color('type', g.type) : undefined}>
          {g.entities.map(e => <Row key={refId(e.ref)} entity={e} selected={sameRef(e.ref, selected)} onClick={() => setSelected(e.ref)} />)}
        </Group>)}
        {mode === 'shot' && shotGroups.map(g => <Group key={g.key || '_'} title={g.label || tr('Sans séquence', 'No sequence')}
          onTitleClick={g.sequence ? () => setSelected(g.sequence!.ref) : undefined} titleSelected={!!g.sequence && sameRef(g.sequence.ref, selected)}>
          {g.shots.map(e => <Row key={refId(e.ref)} entity={e} selected={sameRef(e.ref, selected)} onClick={() => setSelected(e.ref)} />)}
        </Group>)}
      </ResizableColumn>
      {hasAssembly && selectedEntity
        ? <EntityTabs key={refId(selectedEntity.ref)} entity={selectedEntity.ref} tasks={detail} tab={entityTab} onTab={setEntityTab} onOpenAsset={openAsset} />
        : detail}
    </div>
  </div>
}

function PipeBanner({ pipe }: { pipe: PipeInfo | null }) {
  const { tr } = useTr()
  if (!pipe) return null
  const name = providerName(pipe)
  return <div style={{ padding: '7px 12px', fontSize: 12, borderBottom: '1px solid var(--rule)', background: 'var(--bg-deep)', display: 'flex', flexDirection: 'column', gap: 3 }}>
    <div style={{ color: 'var(--ink-2)' }}>
      {tr(`Projet servi par ${name}`, `Project served by ${name}`)}
      {pipe.kitsu?.url && <span style={{ color: 'var(--ink-3)' }}> · {pipe.kitsu.url}</span>}
      <span style={{ color: 'var(--ink-3)' }}> · {tr('lecture seule pour l’instant', 'read only for now')}</span>
    </div>
    {pipe.error && <div style={{ color: 'var(--err)' }}>{pipe.error}</div>}
  </div>
}

function ErrorLine({ error }: { error: ContractError }) {
  const { tr } = useTr()
  const prefix = error.status === 503 ? tr('Pipe injoignable', 'Pipe unreachable')
    : error.status === 404 ? tr('Introuvable', 'Not found') : tr('Erreur', 'Error')
  return <div style={{ padding: '8px 12px', fontSize: 12, color: 'var(--err)' }}>{prefix} : {error.message}</div>
}

function Group({ title, color, children, onTitleClick, titleSelected }: {
  title: string; color?: string; children: React.ReactNode; onTitleClick?: () => void; titleSelected?: boolean
}) {
  return <div style={{ marginBottom: 6 }}>
    <div onClick={onTitleClick} style={{ padding: '4px 12px', fontSize: 11, fontWeight: 600, color: color || 'var(--ink-3)', textTransform: 'uppercase',
      cursor: onTitleClick ? 'pointer' : 'default', background: titleSelected ? 'var(--rule)' : undefined }}>{title}</div>
    {children}
  </div>
}

function Row({ entity, selected, onClick }: { entity: Entity; selected: boolean; onClick: () => void }) {
  const desc = description(entity)
  return <div onClick={onClick} title={desc || undefined}
    style={{ padding: '4px 12px 4px 22px', fontSize: 12, cursor: 'pointer', color: 'var(--ink)', background: selected ? 'var(--rule-2)' : undefined,
      display: 'flex', gap: 8, alignItems: 'baseline' }}>
    <span>{entity.ref.name}</span>
    {desc && <span style={{ color: 'var(--ink-4)', fontSize: 11, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{desc}</span>}
  </div>
}

function EntityDetail({ entity, project }: { entity: Entity; project: string }) {
  const { tr } = useTr()
  const profile = useProfile(project)
  const tasks = useTasks(entity.ref)
  const [openTask, setOpenTask] = useState<string | null>(null)
  const kind = entity.ref.kind.replace('entity:', '')
  const chain = parentParam(entity.ref)
  const desc = description(entity)
  return <div style={{ display: 'flex', flexDirection: 'column', gap: 10, maxWidth: 900 }}>
    <div>
      <div style={{ fontSize: 11, color: 'var(--ink-3)', textTransform: 'uppercase' }}>
        {profile.label('entity', kind)}{chain ? ` · ${chain}` : ''}{entity.type ? ` · ${profile.label('type', entity.type.split(':')[1] ?? '')}` : ''}
      </div>
      <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--ink)' }}>{entity.ref.name}</div>
      {desc && <div style={{ fontSize: 12, color: 'var(--ink-2)', marginTop: 4, whiteSpace: 'pre-wrap' }}>{desc}</div>}
    </div>
    <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--ink-3)', textTransform: 'uppercase' }}>{tr('Tâches', 'Tasks')}</div>
    {tasks.loading && <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>{tr('Chargement…', 'Loading…')}</div>}
    {tasks.error && <ErrorLine error={tasks.error} />}
    {tasks.data && tasks.data.length === 0 && <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>{tr('Aucune tâche.', 'No task.')}</div>}
    {tasks.data && tasks.data.length > 0 && <div style={{ border: '1px solid var(--rule)', borderRadius: 6, overflow: 'hidden' }}>
      {tasks.data.slice().sort((a, b) => a.order - b.order || a.name.localeCompare(b.name)).map(t =>
        <TaskRow key={t.id || t.name} task={t} project={project} open={openTask === (t.id || t.name)}
          onToggle={() => setOpenTask(o => (o === (t.id || t.name) ? null : (t.id || t.name)))} />)}
    </div>}
  </div>
}

function TaskRow({ task, project, open, onToggle }: { task: Task; project: string; open: boolean; onToggle: () => void }) {
  const { tr } = useTr()
  const profile = useProfile(project)
  const status = taskStatus(task)
  const steps = taskSteps(task)
  return <div style={{ borderBottom: '1px solid var(--rule)' }}>
    <div onClick={onToggle} style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr 0.8fr 1.4fr', gap: 10, padding: '6px 10px', fontSize: 12, cursor: 'pointer', alignItems: 'center',
      background: open ? 'var(--bg-deep)' : undefined }}>
      <span style={{ color: 'var(--ink)', fontWeight: 500 }}>{task.name}</span>
      <span style={{ color: 'var(--ink-3)' }}>{steps.map(s => profile.label('step', s)).join(', ')}</span>
      <span>{status
        ? <span style={{ padding: '1px 7px', borderRadius: 4, fontSize: 11, color: 'var(--ink)', border: `1px solid ${profile.color('status', status)}` }}>{profile.label('status', status)}</span>
        : <span style={{ color: 'var(--ink-4)' }}>-</span>}</span>
      <span style={{ color: task.assignees.length ? 'var(--ink-2)' : 'var(--ink-4)' }}>{task.assignees.length ? task.assignees.join(', ') : tr('Personne', 'Nobody')}</span>
    </div>
    {open && <div style={{ padding: '4px 10px 8px 20px', display: 'flex', flexDirection: 'column', gap: 4 }}>
      {steps.length === 0 && <div style={{ fontSize: 11, color: 'var(--ink-3)' }}>{tr('Pas de département, pas de version à lire.', 'No step, no version to read.')}</div>}
      {steps.map(s => <StepVersions key={s} entity={task.entity} step={s} label={profile.label('step', s)} />)}
    </div>}
  </div>
}

function StepVersions({ entity, step, label }: { entity: EntityRef; step: string; label: string }) {
  const { tr } = useTr()
  const versions = useVersions(entity, { step })
  return <div style={{ fontSize: 11, display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
    <span style={{ color: 'var(--ink-3)', minWidth: 80 }}>{label}</span>
    {versions.loading && <span style={{ color: 'var(--ink-3)' }}>…</span>}
    {versions.error && <span style={{ color: versions.error.status === 404 ? 'var(--ink-4)' : 'var(--err)' }}>
      {versions.error.status === 404 ? tr('Rien de publié dans FLUX', 'Nothing published in FLUX') : versions.error.message}</span>}
    {versions.data && (versions.data.length
      ? <span style={{ color: 'var(--ink-2)' }}>{versions.data.map(v => v.label).join('  ')}</span>
      : <span style={{ color: 'var(--ink-4)' }}>{tr('Aucune version', 'No version')}</span>)}
    {!!versions.data?.length && <div style={{ flexBasis: '100%', paddingLeft: 88 }}><LiveVersion entity={entity} traits={{ step }} /></div>}
  </div>
}

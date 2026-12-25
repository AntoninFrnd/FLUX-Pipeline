import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import * as Dialog from '@radix-ui/react-dialog'
import { X } from 'lucide-react'
import { useProject } from '../../ProjectContext'
import { useProduction } from '../../hooks/useProduction'
import { api } from '../../api/client'
import { useSessionState } from '../../hooks/useSessionState'
import { ProductionShot } from './ProductionShot'
import { MenuEdit } from './MenuEdit'
import { MenuSpec } from './MenuSpec'
import { ProductionTracking } from './ProductionTracking'
import { ProductionTree } from './ProductionTree'
import { NewProductionDialog } from './NewProductionDialog'
import { ProductionSettings } from './ProductionSettings'
import type { CreateKind } from './CreateMenu'
import { usePipe } from '../../hooks/usePipe'
import { ProductionContracts } from './ProductionContracts'
import { useTr } from '../../i18n'
import { makeRef } from '../../lib/contracts'
import { EntityTabs, type EntityTab } from '../usd/EntityTabs'

export type Selection = { kind: 'none' } | { kind: 'asset' | 'group' | 'seq' | 'shot'; id: string }
// What to open in Production (favorite, home lists, assembly of an asset). A shot is given as
// type = seq name, name = shot name; an asset may leave its type empty. step is a step token or a
// panel: 'ENTITY' | 'ASSEMBLY' | 'SETTINGS' (upper case, so it never collides with a token value).
export interface FavoriteOpenTarget {
  project: string
  type:    string
  name:    string
  step:    string
  task?:   string
}


// Picks the view from the project's pipe (GET /pipe): a project not served by the FLUX
// backend (pipe.yaml -> Kitsu) gets the contracts view and never mounts useProduction.
export function Production() {
  const { project } = useProject()
  const pipe = usePipe(project || null)
  if (!project) return <NoProject />
  if (pipe.loading) return <div style={{ flex: 1 }} />
  if (!pipe.native) return <ProductionContracts key={project} project={project} pipe={pipe.pipe} />
  return <ProductionNative />
}

function ProductionNative() {
  const { tr } = useTr()
  const { project } = useProject()
  const location = useLocation()
  const navigate = useNavigate()
  const prod = useProduction(project || null)
  const [storedMode, setStoredMode] = useState<'asset' | 'shot'>(() => localStorage.getItem('flux.production.mode') === 'asset' ? 'asset' : 'shot')
  const requestedMode = new URLSearchParams(location.search).get('mode')
  const mode = requestedMode === 'asset' || requestedMode === 'shot' ? requestedMode : storedMode
  useEffect(() => { setStoredMode(mode); localStorage.setItem('flux.production.mode', mode) }, [mode])
  const [selState, setSelState] = useSessionState<{ project: string; sel: Selection }>('prod.selection', { project: project || '', sel: { kind: 'none' } })
  const selection: Selection = selState.project === (project || '') ? selState.sel : { kind: 'none' }
  const setSelection = useCallback((sel: Selection) => setSelState({ project: project || '', sel }), [project, setSelState])
  const [dialog, setDialog] = useState<'new' | 'edit' | null>(null)
  const [createKind, setCreateKind] = useState<CreateKind | undefined>(undefined)
  const openCreate = (kind?: CreateKind) => { setCreateKind(kind); setDialog('new') }
  const [pendingSpec, setPendingSpec] = useState<{ step: string; task?: string; version?: string } | null>(null)
  const [entityTab, setEntityTab] = useState<EntityTab>('tasks')
  const favorite = (location.state as { openFavorite?: FavoriteOpenTarget } | null)?.openFavorite
  useEffect(() => {
    if (!favorite || favorite.project !== project) return
    const asset = prod.state.assets.find(a => a.name === favorite.name && (!favorite.type || a.type === favorite.type))
    // A shot target (home "Mes tâches", retake 07): type = sequence name, name = shot name.
    const seq = asset ? undefined : prod.state.sequences.find(s => s.name === favorite.type)
    const shot = seq ? prod.state.shots.find(s => s.seq_id === seq.id && s.name === favorite.name) : undefined
    if (!asset && !shot) return
    const kind = asset ? 'asset' : 'shot'
    setStoredMode(kind); setSelection({ kind, id: (asset ?? shot)!.id })
    const opensAssembly = favorite.step === 'ASSEMBLY'
    if (opensAssembly) setEntityTab('assembly')
    setPendingSpec({ step: opensAssembly ? 'ENTITY' : favorite.step, task: favorite.task })
    navigate(`/production?mode=${kind}`, { replace: true, state: null })
  }, [favorite, project, prod.state.assets, prod.state.shots, prod.state.sequences])
  const openEntity = (sel: Selection) => {
    setSelection(sel)
    if (sel.kind === 'asset' || sel.kind === 'shot') navigate(`/production?mode=${sel.kind}`, { replace: true })
    setPendingSpec({ step: 'ENTITY' })
  }
  const openAsset = (name: string) => {
    const asset = prod.state.assets.find(a => a.name === name)
    if (asset) openEntity({ kind: 'asset', id: asset.id })
  }
  if (!project) return <NoProject />
  return <div style={{ flex: 1, display: 'flex', minHeight: 0, minWidth: 0, zoom: 0.9 }}>
    <ProductionTree project={project} state={prod.state} setState={prod.setState} selection={selection} onOpen={openEntity}
      onEditGroup={id => { setSelection({ kind: 'group', id }); setDialog('edit') }} />
    <MenuSpec state={prod.state} setState={prod.setState} selection={selection} publishesByTask={prod.publishesByTask} loading={prod.loading} workspaceMode={mode}
      initialOpen={pendingSpec} onInitialOpenApplied={() => setPendingSpec(null)}
      main={<ProductionTracking key={`${project}:${mode}`} project={project} mode={mode} state={prod.state} setState={prod.setState} selection={selection} setSelection={setSelection} loading={prod.loading} publishesByTask={prod.publishesByTask}
        onEdit={() => setDialog('edit')} onNew={openCreate} onSettings={() => setPendingSpec({ step: 'SETTINGS' })}
        onOpenEntity={openEntity}
        onOpenDetail={(sel, task, subtask, version) => { setSelection(sel); setPendingSpec({ step: task.name, task: subtask, version }) }} />}
      settingsPane={<ProductionSettings key={`${project}:${mode}`} project={project} state={prod.state} setState={prod.setState} mode={mode} />}
      entityView={id => {
        const asset = prod.state.assets.find(a => a.id === id)
        const shot = prod.state.shots.find(a => a.id === id)
        if (!asset && !shot) return null
        const sequence = prod.state.sequences.find(s => s.id === shot?.seq_id)
        const entity = asset ? makeRef(project, 'asset', asset.name)
          : makeRef(project, 'shot', shot!.name, sequence ? makeRef(project, 'sequence', sequence.name) : null)
        return <EntityTabs key={id} entity={entity} tab={entityTab} onTab={setEntityTab} onOpenAsset={openAsset} tasks={<ProductionTracking key={`${project}:entity:${id}`} project={project} mode={asset ? 'asset' : 'shot'} onlyEntityId={id} state={prod.state} setState={prod.setState} selection={selection} setSelection={setSelection} loading={prod.loading} publishesByTask={prod.publishesByTask}
          onEdit={() => setDialog('edit')} onNew={openCreate} onSettings={() => setPendingSpec({ step: 'SETTINGS' })} onOpenEntity={openEntity}
          onOpenDetail={(sel, task, subtask, version) => { setSelection(sel); setPendingSpec({ step: task.name, task: subtask, version }) }} />} />
      }}
      timeline={mode === 'shot' ? <div style={{ flex: 1, overflow: 'auto' }}><ProductionShot state={prod.state} setState={prod.setState} selection={selection} setSelection={setSelection} onEntityClicked={() => setDialog('edit')} onCreate={openCreate} /></div> : undefined} />
    {dialog === 'new' && <NewProductionDialog key={`${project}:${mode}:${createKind ?? ''}`} initialKind={createKind} project={project} mode={mode} state={prod.state} setState={prod.setState} selection={selection} setSelection={setSelection} onClose={() => setDialog(null)} />}
    <Dialog.Root open={dialog === 'edit'} onOpenChange={open => { if (!open) setDialog(null) }}><Dialog.Portal><Dialog.Overlay className="production-dialog-overlay" /><Dialog.Content className="production-dialog production-entity-dialog">
      <div className="production-dialog-heading"><Dialog.Title>{tr('Éditer l’entité', 'Edit the entity')}</Dialog.Title><Dialog.Close aria-label={tr('Fermer', 'Close')}><X size={16} /></Dialog.Close></div><Dialog.Description>{tr('Configuration de l’entité sélectionnée', 'Configuration of the selected entity')}</Dialog.Description>
      <MenuEdit project={project} state={prod.state} setState={prod.setState} selection={selection} setSelection={setSelection} mode={selection.kind === 'asset' || selection.kind === 'group' ? 'asset' : 'shot'} activeCategory={null} publishesByTask={prod.publishesByTask} sequencesOnDisk={prod.sequencesOnDisk} shotsOnDisk={prod.shotsOnDisk} />
    </Dialog.Content></Dialog.Portal></Dialog.Root>
  </div>
}

// Shown when FLUX has no active project: create one here (also from Create > Projet and the Folder Manager root).
function NoProject() {
  const { tr } = useTr()
  const { projects, setProject, refreshProjects } = useProject()
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const create = async () => {
    const clean = name.trim()
    if (!clean) return
    setBusy(true); setError('')
    try {
      const r = await api.createProject(clean)
      await refreshProjects()
      setProject(r.name)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false) }
  }
  return <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
    <div style={{ width: 320, display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--ink)' }}>{projects.length ? tr('Aucun projet actif', 'No active project') : tr('Aucun projet', 'No project')}</div>
      <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>
        {projects.length ? tr('Choisis un projet dans la barre latérale ou crées-en un nouveau.', 'Choose a project in the sidebar or create a new one.') : tr('Crée ton premier projet, ou demande au Lead d\'une équipe de vous ajouter au sien.', 'Create your first project, or ask the Lead of a team to add you to theirs.')}
      </div>
      <input autoFocus style={{ padding: '6px 8px', borderRadius: 5, border: '1px solid var(--rule-2)', background: 'var(--bg-deep)', color: 'var(--ink)', fontSize: 12 }} value={name} placeholder={tr('Nom du projet', 'Project name')} onChange={e => setName(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') void create() }} />
      {error && <div style={{ fontSize: 11, color: 'var(--err)' }}>{error}</div>}
      <button className="btn primary" disabled={!name.trim() || busy} onClick={() => void create()}>{tr('Créer le projet', 'Create the project')}</button>
    </div>
  </div>
}

// TaskDetail: what an open task shows, in tabs. In the table the row of the task grows into it and stays its header:
// name, statuses and arrow to close. Task: its image, what an artist does (resume the scene,
// publish, import) and the comments. Versions, USD, then Advanced: the note, progress, subtasks and path.
//
// Also used for the Subtask view; when `subtaskFilter` is set, the Subtasks
// section is hidden and detail state (notes/completion/comments) writes into
// `step_details[<taskName>|<subtask>]` — passed as `detailKey`.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import * as Menu from '@radix-ui/react-dropdown-menu'
import {
  Clapperboard, Copy, Download, Film, FolderOpen, FolderTree, Heart, History,
  Image as ImageIcon, MoreHorizontal, RotateCcw, Trash2, UploadCloud, X,
} from 'lucide-react'
import { api, tasksOfStep, type FluxTokens, type RefVersion } from '../../api/client'
import { readSession, useSessionState, writeSession } from '../../hooks/useSessionState'
import { openInKeyframe } from '../../lib/keyframe'
import { useI18n, useTr } from '../../i18n'
import { useProject } from '../../ProjectContext'
import { RetakeBox, TaskThread, useRoles } from './TaskThread'
import { carriesFiles, droppedFilePaths } from '../../lib/droppedFiles'
import { softwareOfScene } from '../../lib/taskSoftware'
import { addSceneFiles, workTask } from '../../lib/workScenes'
import { taskThread } from './threadParts'
import { assigneeIncludes } from './tracking'
import { useSettings } from '../../hooks/useSettings'
import type {
  ProductionAsset as Asset,
  ProductionComment, ProductionPublish,
  ProductionStep, ProductionStepDetail,
} from '../../types'
import { expandFluxPath, taskColorFromName } from './util'
import { notifyRefChange } from './previewSourceStore'
import { publishOfVersion, publishVersion, sortPublishes } from './taskPublishes'
import { LiveVersionsOfFiles } from '../../components/shared/LiveVersion'
import { makeRef, type EntityRef } from '../../lib/contracts'
import { OpenInMenu } from '../../components/shared/OpenInMenu'
import { WorkFiles } from './WorkFiles'
import { TaskUsd, usdReadiness, useUsd } from './TaskUsd'

type TaskTab = 'task' | 'retakes' | 'versions' | 'usd' | 'advanced'

interface Props {
  asset:         Asset
  task:          ProductionStep
  entityKind:    'asset' | 'shot' | 'seq'       // asset shim carries seq/shot names for shots
  publishes:     ProductionPublish[]
  subtaskFilter: string | null
  detailKey:     string                         // step_details key : "<task>" or "<task>|<subtask>"
  taskLabel:     string                         // what the board calls it: the department, then the subtask
  header:        React.ReactNode                // its status, clickable; null in the table, where the row is the header
  fallbackImage: string                         // shown while the task has no image of its own ('' = none)
  initialVersion?: string                       // version picked from the entity context menu
  onClose:       () => void
  onPatchTask:   (patch: Partial<ProductionStep>) => void
  onPatchDetail: (patch: Partial<ProductionStepDetail>) => void
  onRetake:      () => void                      // someone asked for a retake
}

const nid = (prefix: string) => `${prefix}_${Math.random().toString(36).slice(2, 12)}`

export function TaskDetail({
  asset, task, entityKind, publishes, subtaskFilter, detailKey,
  initialVersion, taskLabel, header, fallbackImage, onClose,
  onPatchTask, onPatchDetail, onRetake,
}: Props) {
  const { tr } = useTr()
  const { t }        = useI18n()
  const navigate     = useNavigate()
  const { settings } = useSettings()
  const { project }  = useProject()
  const workspace    = settings?.workspace
  const color        = taskColorFromName(task.name)

  const detail: ProductionStepDetail = asset.step_details?.[detailKey] || { notes: '', completion: 0, comments: [] }
  const [subtaskInput, setSubtaskInput] = useState('')
  // Project-relative root of this task/subtask (from PathBrowser) — the /ref
  // embed folder lives under it. Empty until tokens resolve; refError says why.
  const [refBasePath, setRefBasePath] = useState('')
  const [refError, setRefError] = useState('')
  // Kept from one task to the next: looking at the USD of a shot, then clicking another, shows its USD.
  const [chosenTab, setTab] = useSessionState<TaskTab>('production.taskTab', 'task')
  // Current STEP/TASK selection mirrored up from PathBrowser — feeds "Publish here".
  const [sel, setSel] = useState<{ task: string; instance: string }>({ task: '', instance: '' })

  const sortedPublishes = sortPublishes(publishes)
  const latestPublish = sortedPublishes[0] ?? null
  const publishedFiles = sortedPublishes.map(p => p.file)
  // A sequence has no publish address; a shot shim carries its sequence in "type".
  const entity: EntityRef | null = !project || entityKind === 'seq' ? null
    : entityKind === 'asset' ? makeRef(project, 'asset', asset.name)
    : makeRef(project, 'shot', asset.name, makeRef(project, 'sequence', asset.type))
  const usd = useUsd(entity)
  const work = project ? workTask(project, task.name, entityKind, asset.type, asset.name) : null
  const usdState = usdReadiness(usd.assembly, tr)
  const usdTab: { key: TaskTab; label: string; state?: string } = { key: 'usd', label: 'USD', state: usdState }
  const title = `${asset.name} · ${taskLabel}`
  const messages = detail.comments?.length ?? 0
  const tabs: { key: TaskTab; label: string; state?: string }[] = [
    { key: 'task', label: taskLabel },
    { key: 'retakes', label: messages ? `Retakes · ${messages}` : 'Retakes' },
    { key: 'versions', label: 'Versions' },
    ...(entity ? [usdTab] : []),
    { key: 'advanced', label: tr('Avancé', 'Advanced') },
  ]
  const tab = chosenTab === 'usd' && !entity ? 'task' : chosenTab
  // The publish to import: the version asked from the context menu, else the newest.
  const selPublish = publishOfVersion(sortedPublishes, initialVersion) ?? latestPublish
  const selVersion = selPublish ? publishVersion(selPublish.file) : ''

  const addSubtask = () => {
    const v = formatToken(subtaskInput)
    if (!v) return
    if (!task.known_tasks.includes(v)) {
      onPatchTask({ known_tasks: [...task.known_tasks, v] })
    }
    setSubtaskInput('')
  }
  const roles = useRoles(project)
  const thread = taskThread(sortedPublishes, detail.comments ?? [])
  const username = (settings?.username || 'unknown').toUpperCase()
  // What the artist of the task writes is an answer. Any other message is a retake, listed on the home page of the artist.
  const answering = assigneeIncludes(detail.assignee, username)
  const postMessage = (txt: string) => {
    const asRetake = !answering
    const now = new Date()
    const comment: ProductionComment = {
      id: nid('c'), text: txt,
      author: username,
      date: now.toLocaleDateString('sv-SE'),   // YYYY-MM-DD of this PC, like the time
      time: now.toTimeString().slice(0, 5),
      ...(asRetake ? { kind: 'retake' as const } : {}),   // absent = answer
      ...(selVersion ? { version: selVersion } : {}),
    }
    onPatchDetail({ comments: [...(detail.comments || []), comment] })
    if (asRetake) onRetake()
    // Fan out an activity event so anyone with this task in their favorites
    // sees it in Activity under the "Fav" filter.
    if (project) {
      void api.notifyProductionComment(project, {
        type: asset.type, name: asset.name,
        step: task.name, task: subtaskFilter, text: txt, retake: asRetake,
      }).catch(() => { /* non-fatal — the comment is already persisted */ })
    }
  }
  const removeComment = (id: string) => {
    onPatchDetail({ comments: (detail.comments || []).filter(c => c.id !== id) })
  }

  const openInFolderManager = (p: ProductionPublish) => {
    if (!p.dest_folder) return
    navigate('/projects', { state: { openPath: expandFluxPath(p.dest_folder, workspace) } })
  }
  const openInExplorer = (p: ProductionPublish) => {
    if (!p.dest_folder) return
    void window.electronAPI?.openPath?.(expandFluxPath(p.dest_folder, workspace))
  }
  const copyPath = (p: ProductionPublish) => {
    if (!p.dest_folder) return
    void navigator.clipboard.writeText(expandFluxPath(p.dest_folder, workspace)).then(
      () => toast.success(tr('Chemin copié', 'Path copied')),
      () => toast.error(tr('Copie impossible', 'Could not copy')),
    )
  }

  // Absolute path of this task/subtask's own folder (resolved via the selector).
  const taskFolderAbs = refBasePath && project
    ? expandFluxPath(`$FLUX/DOSSIER_PROJETS/${project}/${refBasePath}`, workspace)
    : ''
  const copyTaskFolder = () => {
    if (!taskFolderAbs) { toast.error(tr('Chemin non résolu', 'Path not resolved')); return }
    void navigator.clipboard.writeText(taskFolderAbs).then(
      () => toast.success(tr('Chemin copié', 'Path copied')),
      () => toast.error(tr('Copie impossible', 'Could not copy')),
    )
  }
  const openTaskFolder = () => {
    if (!taskFolderAbs) { toast.error(tr('Chemin non résolu', 'Path not resolved')); return }
    navigate('/projects', { state: { openPath: taskFolderAbs } })
  }

  // Open the Publisher with the composer pre-filled from this step / task, ready to
  // publish (ADR 0097 slots). Assets → asset mode; shots / seqs → shot mode.
  const goPublishHere = (files: string[] = []) => {
    const step = sel.task || task.step_tokens[0] || task.name || ''
    const taskTok = subtaskFilter || ''      // empty: the Publisher takes the step's default task
    if (entityKind === 'asset') {
      navigate('/publisher', { state: { prefill: {
        project, mode: 'asset',
        sel: { type: asset.type, name: asset.name, step, task: taskTok, variant: '' }, files,
      } } })
    } else {
      // shot: type = seq name, name = shot name; seq: name = seq name (shot left blank)
      const seq  = entityKind === 'shot' ? asset.type : asset.name
      const shot = entityKind === 'shot' ? asset.name : ''
      navigate('/publisher', { state: { prefill: {
        project, mode: 'shot',
        sel: { seq, shot, step, task: taskTok, variant: '' }, files,
      } } })
    }
  }

  // Files or folders dropped from Windows: a scene is the next work version, anything else goes to the Publisher.
  const [dropping, setDropping] = useState(false)
  const [droppedScenes, setDroppedScenes] = useState(0)
  const takeDrop = async (e: React.DragEvent) => {
    const paths = await droppedFilePaths(e)
    if (!paths.length) { toast.info(tr('Déposer un fichier : seulement dans FLUX (Electron).', 'Dropping a file: only in the FLUX app.')); return }

    const scenes = work ? paths.filter(softwareOfScene) : []
    const others = paths.filter(path => !scenes.includes(path))
    if (work && scenes.length) {
      await addSceneFiles(tr, work, scenes, '')
      setDroppedScenes(count => count + scenes.length)
    }
    if (others.length) goPublishHere(others)
  }

  const artist = (subtaskFilter ? asset.step_details?.[`${task.name}|${subtaskFilter}`]?.assignee : undefined)
    ?? asset.step_details?.[task.name]?.assignee ?? ''
  const takeTask = () => {
    const me = settings?.username?.trim()
    if (me) onPatchDetail({ assignee: me })
    else toast.error(tr('Écris ton nom dans les paramètres.', 'Enter your name in the settings.'))
  }

  return (
    <section className="task-panel" aria-label={title} data-dropping={dropping || undefined}
      onDragOver={e => { if (carriesFiles(e)) { e.preventDefault(); setDropping(true) } }}
      onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropping(false) }}
      onDrop={e => { setDropping(false); if (carriesFiles(e)) { e.preventDefault(); void takeDrop(e) } }}>
      {header && <header className="task-head">
        <h3 title={title}>{title}</h3>
        {header}
        <span className="flex-1" />
        <button className="task-icon" onClick={onClose} title={tr('Fermer', 'Close')} aria-label={tr('Fermer la tâche', 'Close the task')}>
          <X size={14} strokeWidth={1.75} />
        </button>
      </header>}
      <div className="task-bar">
        <div role="tablist" className="task-tabs">
          {tabs.map(({ key, label, state }) => (
            <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)} title={state}>
              {label}{state && <span> · {state}</span>}
            </button>
          ))}
        </div>
        <TaskMenu asset={asset} task={task} subtask={subtaskFilter} onCopyPath={copyTaskFolder} onOpenFolder={openTaskFolder} />
      </div>

      <div className="task-body" hidden={tab !== 'task'}>
        <MediaEmbed project={project || ''} relPath={refBasePath} unresolved={refError} color={color} fallbackImage={fallbackImage}
          context={`${entityKind === 'shot' ? `${asset.type} ${asset.name}` : asset.name} · ${task.name}${subtaskFilter ? ` · ${subtaskFilter}` : ''}`} />

        <div className="task-act">
          {artist ? <span className="task-artist">{artist}</span>
            : <button type="button" className="task-btn" onClick={takeTask}>{tr('Je prends cette tâche', 'I take this task')}</button>}
          {work && <WorkFiles key={droppedScenes} work={work} published={sortedPublishes.map(publish => publish.path ?? '')} />}
          <div className="task-actions">
            <button onClick={() => goPublishHere()} className="task-btn"><UploadCloud size={13} strokeWidth={1.75} />{tr('Publier', 'Publish')}</button>
            {selPublish && <OpenInMenu project={project || ''} relPath={selPublish.path ?? ''} label={`${tr('Importer', 'Import')} ${selVersion}`.trim()} />}
          </div>
          {detail.notes?.trim() && <p className="task-note" title={detail.notes}>{detail.notes}</p>}
        </div>

        <div className="task-talk">
          <div className="task-latest"><TaskThread parts={thread.slice(-1)} roles={roles} onRemove={removeComment} /></div>
          <RetakeBox answering={answering} onSend={postMessage} />
        </div>
      </div>

      {tab === 'retakes' && (
        <div className="task-body task-halves">
          <div className="task-list"><TaskThread parts={thread} roles={roles} onRemove={removeComment} /></div>
          <RetakeBox answering={answering} onSend={postMessage} />
        </div>
      )}

      {tab === 'versions' && (
        <div className="task-body task-halves">
          <div className="task-list">
            <h4>{tr('Publiées', 'Published')}</h4>
            {!latestPublish && <p className="task-empty">{t('prod.noPublishes')}</p>}
            {entity && <LiveVersionsOfFiles entity={entity} files={publishedFiles} />}
            {sortedPublishes.map(publish => (
              <PublishRow
                key={publish.id}
                p={publish}
                onOpen={() => openInFolderManager(publish)}
                onCopy={() => copyPath(publish)}
                onExplorer={() => openInExplorer(publish)}
              />
            ))}
          </div>
          <div className="task-list">
            <h4>{tr('Scènes de travail', 'Work scenes')}</h4>
            {work && <WorkFiles work={work} history />}
          </div>
        </div>
      )}

      {tab === 'usd' && entity && <TaskUsd entity={entity} usd={usd} publishes={sortedPublishes} />}

      {/* Stays mounted when hidden: the path resolves the folder of the menu and of the references. */}
      <div className="task-body" hidden={tab !== 'advanced'}>
        <div className="task-list">
          <h4>{t('prod.notes')}</h4>
          {/* Global task note (step_details[key].notes), always editable, saved on change. */}
          <textarea
            value={detail.notes || ''}
            onChange={e => onPatchDetail({ notes: e.target.value })}
            placeholder={t('prod.taskNotePlaceholder')}
            rows={3}
            style={_textarea}
          />
          <h4>{t('prod.progress')}</h4>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <input
              type="range" min={0} max={100} step={5}
              value={detail.completion ?? 0}
              onChange={e => onPatchDetail({ completion: Number(e.target.value) })}
              style={{ flex: 1, accentColor: 'var(--accent)' }}
              aria-label={t('prod.progress')}
            />
            <span style={{ fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-2)', minWidth: 34, textAlign: 'right' }}>{detail.completion ?? 0}%</span>
          </div>
        </div>

        <div className="task-list">
          {!subtaskFilter && <>
            <h4>{t('prod.subtasks')}</h4>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginBottom: 6 }}>
              {task.known_tasks.map(s => <span key={s} style={_tag} title={s}>{s}</span>)}
              {task.known_tasks.length === 0 && <span style={{ fontSize: 11, color: 'var(--ink-4)' }}>—</span>}
            </div>
            <input
              value={subtaskInput}
              onChange={e => setSubtaskInput(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') addSubtask() }}
              placeholder={t('prod.addSubtask')}
              style={{ ..._input, width: '100%', boxSizing: 'border-box' }}
            />
          </>}
        </div>

        <div className="task-list">
          <h4>{tr('Chemin', 'Path')}</h4>
          <PathBrowser
            project={project || ''}
            asset={asset}
            task={task}
            entityKind={entityKind}
            subtaskFilter={subtaskFilter}
            onPatchTask={onPatchTask}
            onResolvedPath={(p, err) => { setRefBasePath(p); setRefError(err || '') }}
            onSelChange={(task, instance) => setSel({ task, instance })}
          />
        </div>
      </div>
    </section>
  )
}

// ── one row of the published versions ──────────────────────
function PublishRow({ p, onOpen, onCopy, onExplorer }: {
  p:          ProductionPublish
  onOpen:     () => void
  onCopy:     () => void
  onExplorer: () => void
}) {
  // Publish comment on hover — positioned `fixed` at the cursor so it is never
  // clipped by the surrounding overflow:auto containers.
  const { tr } = useTr()
  const [tip, setTip] = useState<{ x: number; y: number } | null>(null)
  const comment = (p.description || '').trim()
  // "Importer dans >" like the Folder Manager (2026-09-26): the published file.
  const { project } = useProject()
  const rel = p.path ?? ''
  return (
    <div
      onClick={onOpen}
      onMouseMove={e => { if (comment) setTip({ x: e.clientX, y: e.clientY }) }}
      onMouseLeave={() => setTip(null)}
      style={{
        padding: '5px 8px', borderRadius: 5,
        border: '1px solid var(--rule-2)', background: 'var(--paper)',
        marginBottom: 3, display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer',
      }}
    >
      {tip && comment && (
        <div style={{
          position: 'fixed', left: tip.x + 14, top: tip.y + 14, zIndex: 4000,
          maxWidth: 320, padding: '7px 10px', borderRadius: 6, pointerEvents: 'none',
          background: 'var(--paper)', border: '1px solid var(--rule-2)', boxShadow: 'var(--shadow-md)',
          fontFamily: 'var(--sans)', fontSize: 11, color: 'var(--ink)', lineHeight: 1.45, whiteSpace: 'pre-wrap',
        }}>
          <span style={{
            display: 'block', marginBottom: 2, fontFamily: 'var(--mono)', fontSize: 10,
            color: 'var(--ink-4)', textTransform: 'uppercase', letterSpacing: '0.06em',
          }}>{tr('Commentaire', 'Comment')}</span>
          {comment}
        </div>
      )}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 11, color: 'var(--ink)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontFamily: 'var(--mono)' }}>
          {p.file}
        </div>
        <div style={{ fontSize: 10, color: 'var(--ink-4)', marginTop: 1 }}>
          {p.user} · {p.date} {p.time}
        </div>
        {comment && (
          <div style={{ fontSize: 10, color: 'var(--ink-2)', marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {comment}
          </div>
        )}
      </div>
      {rel && <OpenInMenu project={project} relPath={rel} compact />}
      <button style={_miniIconBtn} title={tr('Copier', 'Copy')} onClick={e => { e.stopPropagation(); onCopy() }}>
        <Copy size={9} strokeWidth={1.75} />
      </button>
      <button style={_miniIconBtn} title="Folder Manager" onClick={e => { e.stopPropagation(); onOpen() }}>
        <FolderTree size={9} strokeWidth={1.75} />
      </button>
      <button style={_miniIconBtn} title={tr('Explorateur', 'Explorer')} onClick={e => { e.stopPropagation(); onExplorer() }}>
        <FolderOpen size={9} strokeWidth={1.75} />
      </button>
    </div>
  )
}

// ── rare actions of the task ─────────────────────────────────────────────────
function TaskMenu({ asset, task, subtask, onCopyPath, onOpenFolder }: {
  asset:        Asset
  task:         ProductionStep
  subtask:      string | null
  onCopyPath:   () => void
  onOpenFolder: () => void
}) {
  const { tr } = useTr()
  const { isFavorite, toggle } = useFavoriteBinding(asset, task, subtask)
  return (
    <Menu.Root modal={false}>
      <Menu.Trigger className="task-icon" title={tr('Autres actions', 'More actions')} aria-label={tr('Autres actions', 'More actions')}>
        <MoreHorizontal size={12} strokeWidth={1.75} />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content className="production-context-menu" align="end" collisionPadding={10}>
          <Menu.Item className="production-menu-item" onSelect={onOpenFolder}>
            <FolderTree size={13} />{tr('Ouvrir dans le Folder Manager', 'Open in the Folder Manager')}
          </Menu.Item>
          <Menu.Item className="production-menu-item" onSelect={onCopyPath}>
            <Copy size={13} />{tr('Copier le chemin du dossier', 'Copy the folder path')}
          </Menu.Item>
          <Menu.Item className="production-menu-item" onSelect={() => void toggle()}>
            <Heart size={13} fill={isFavorite ? 'var(--accent)' : 'none'} />
            {isFavorite ? tr('Retirer des favoris', 'Remove from favorites') : tr('Ajouter aux favoris', 'Add to favorites')}
          </Menu.Item>
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  )
}

// tiny local hook wrapping the shared favorite store — declared inline so this
// file remains self-contained; the real store lives in ../../hooks/useFavorites
import { useFavoriteBinding } from '../../hooks/useFavorites'
import { formatToken } from '../../lib/fluxNaming'

// ── path browser ─────────────────────────────────────────────────────────────
// Compact token selector. Four slots: TYPE / NAME / STEP / TASK. TYPE +
// NAME are pinned to the current asset; STEP and TASK are selectable
// dropdowns fed by the project's tokens.json (+ subtasks the artist has
// actually seen on this task). Each slot change composes a new project-relative
// path and writes it to task.path_override; the resolved path is bubbled up via
// onResolvedPath so the /ref embed folder can be located.
function PathBrowser({ project, asset, task, entityKind, subtaskFilter, onPatchTask, onResolvedPath, onSelChange }: {
  project:        string
  asset:          Asset
  task:           ProductionStep
  entityKind:     'asset' | 'shot' | 'seq'
  subtaskFilter:  string | null
  onPatchTask:    (patch: Partial<ProductionStep>) => void
  onResolvedPath: (path: string, error?: string) => void   // '' + error = unresolved, and why
  onSelChange:    (task: string, instance: string) => void
}) {
  const { t } = useI18n()
  const [tokens, setTokens] = useState<Partial<FluxTokens>>({})
  useEffect(() => {
    let ok = true
    if (!project) { setTokens({}); return }
    api.getTokens(project).then(r => { if (ok) setTokens(r.tokens || {}) }).catch(() => { if (ok) setTokens({}) })
    return () => { ok = false }
  }, [project])

  // Effective selection: what the slots currently point at. STEP defaults to the
  // row's first step token; TASK defaults to the task filter (in a task view) else empty.
  const [selTask, setSelTask]         = useState<string>(() => (task.step_tokens[0] || task.name))
  const [selInstance, setSelInstance] = useState<string>(() => (subtaskFilter || ''))
  useEffect(() => { setSelTask((task.step_tokens[0] || task.name)) }, [task.id, task.step_tokens, task.name])
  useEffect(() => { setSelInstance((subtaskFilter || '')) }, [subtaskFilter, task.id])

  // The entity folder (ADR 0097 layout): assets/{type}/{name}, shots/[{ep}/]{seq}[/{shot}].
  // A shot carries its sequence name in asset.type (MenuSpec toAssetShim).
  const entityPath = useMemo(() => {
    if (entityKind === 'asset') return `assets/${asset.type}/${asset.name}`
    const seq = entityKind === 'shot' ? asset.type : asset.name
    const ep = tokens.seq?.[seq]
    return ['shots', ep, seq, entityKind === 'shot' ? asset.name : ''].filter(Boolean).join('/')
  }, [entityKind, asset.type, asset.name, tokens.seq])

  const composeFromSlots = (step: string, taskTok: string): string =>
    [entityPath, step, step && taskTok].filter(Boolean).join('/')

  // STEP options: the project's shot steps for a shot / seq, its asset steps for an asset.
  const isShotLike = entityKind === 'shot' || entityKind === 'seq'
  const taskOptions = useMemo(
    () => [...new Set(isShotLike ? tokens.step_shot ?? [] : tokens.step ?? [])].sort(),
    [tokens.step, tokens.step_shot, isShotLike])
  // TASK options: the tasks of the picked step (tokens.json) plus the row's known tasks.
  const instanceOptions = useMemo(
    () => [...new Set([...tasksOfStep(tokens, selTask, isShotLike), ...task.known_tasks])].sort(),
    [tokens, selTask, isShotLike, task.known_tasks])

  // Writing a slot change: recompute + push to override.
  const pickTask = (v: string) => {
    setSelTask(v)
    onPatchTask({ path_override: composeFromSlots(v, selInstance) })
  }
  const pickInstance = (v: string) => {
    setSelInstance(v)
    onPatchTask({ path_override: composeFromSlots(selTask, v) })
  }

  // Resolve the /ref root on the backend (authoritative, ADR 0097 layout). Driven by
  // the current STEP / TASK selection so the embed follows the selector.
  useEffect(() => {
    if (!project) { onResolvedPath('', t('prod.refNoProject')); return }
    // Empty sequence name = the shot's sequence was not found: refuse with a clear
    // reason instead of resolving a wrong folder.
    const seqName = (asset.type || '').trim()
    if (entityKind === 'shot' && !seqName) { onResolvedPath('', t('prod.refNoSeq')); return }
    let ok = true
    const params = entityKind === 'asset'
      ? { kind: 'asset' as const, type: asset.type, name: asset.name, step: selTask, task: selInstance }
      : entityKind === 'shot'
        ? { kind: 'shot' as const, seq: seqName, shot: asset.name, step: selTask, task: selInstance }
        : { kind: 'seq' as const,  seq: asset.name, step: selTask, task: selInstance }
    api.resolveRefPath(project, params)
      .then(r => { if (ok) onResolvedPath(r.rel_path || '', r.rel_path ? '' : t('prod.refUnresolved')) })
      .catch(e => { if (ok) onResolvedPath('', t('prod.refResolveFailed', { err: e instanceof Error ? e.message : String(e) })) })
    return () => { ok = false }
  }, [project, entityKind, asset.type, asset.name, selTask, selInstance])   // eslint-disable-line react-hooks/exhaustive-deps

  // Bubble the current STEP / TASK selection up so "Publish here" can prefill.
  useEffect(() => { onSelChange(selTask, selInstance) }, [selTask, selInstance])   // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div style={{
      border: '1px solid var(--rule-2)',
      borderRadius: 6, padding: '8px 10px', marginBottom: 10,
      background: 'var(--paper)',
    }}>
      {/* four-slot token selector */}
      <div style={{
        display: 'grid', gridTemplateColumns: '1fr 1fr 1fr 1fr',
        gap: 6,
      }}>
        <Slot label="TYPE" locked>
          <span style={_slotLocked}>{asset.type}</span>
        </Slot>

        <Slot label="NAME" locked>
          <span style={_slotLocked}>{asset.name}</span>
        </Slot>

        <Slot label="STEP">
          <select value={selTask} onChange={e => pickTask(e.target.value)} style={_slotSelect}>
            {!taskOptions.includes(selTask) && selTask && <option value={selTask}>{selTask}</option>}
            {taskOptions.map(o => <option key={o} value={o}>{o}</option>)}
          </select>
        </Slot>

        <Slot label="TASK">
          <select value={selInstance} onChange={e => pickInstance(e.target.value)} style={_slotSelect}>
            <option value="">—</option>
            {!instanceOptions.includes(selInstance) && selInstance && <option value={selInstance}>{selInstance}</option>}
            {instanceOptions.map(o => <option key={o} value={o}>{o}</option>)}
          </select>
        </Slot>
      </div>
    </div>
  )
}

function Slot({ label, locked, children }: { label: string; locked?: boolean; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 3, minWidth: 0 }}>
      <span style={{
        fontFamily: 'var(--mono)', fontSize: 10, letterSpacing: '0.08em',
        color: locked ? 'var(--ink-4)' : 'var(--ink-3)', textTransform: 'uppercase',
      }}>{label}</span>
      {children}
    </div>
  )
}

const _slotSelect: React.CSSProperties = {
  background: 'var(--paper)', color: 'var(--ink)',
  border: '1px solid var(--rule-2)', borderRadius: 5,
  padding: '4px 6px', fontSize: 11, fontFamily: 'var(--mono)',
  letterSpacing: '0.03em', outline: 'none',
  minWidth: 0, width: '100%',
}
const _slotLocked: React.CSSProperties = {
  padding: '4px 8px', borderRadius: 5,
  background: 'var(--paper-2)', border: '1px solid var(--rule-2)',
  color: 'var(--ink-3)', fontFamily: 'var(--mono)', fontSize: 11,
  letterSpacing: '0.04em',
  overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
}

// ── media embed (reference images / videos / playblasts, /ref folder) ────────
// A single-slot viewer below the recent publishes: drop an image or video to
// deposit a new version on disk; the newest (LIVE) shows by default. Videos
// play on hover (muted, looping, no controls). Click opens a full-screen
// overlay; clicking the greyed backdrop minimises it back.
// Retake 10: a strip UNDER the media (never over it) names the version shown;
// "Versions" lists every deposit from the ref folder's modif log (author, date,
// status, thumbnail) to watch an older one, with "Dernière version" to come
// back. The choice is kept for the session per zone. Keyframe Pro opens the
// shown version with the other versions of the folder (retake 09).
const _IMAGE_EXT = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'apng', 'avif', 'svg']
const _VIDEO_EXT = ['mp4', 'webm', 'ogv', 'ogg', 'm4v', 'mov', 'mkv']

function isAcceptedMedia(file: File): boolean {
  if (file.type.startsWith('audio/')) return false
  if (file.type.startsWith('image/') || file.type.startsWith('video/')) return true
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  return _IMAGE_EXT.includes(ext) || _VIDEO_EXT.includes(ext)
}

const viewKey = (project: string, relPath: string) => `ref.view:${project}:${relPath}`

function MediaEmbed({ project, relPath, unresolved, color, context, fallbackImage }: {
  project: string
  relPath: string
  fallbackImage: string    // the thumbnail of the shot or asset, while nothing was dropped here
  unresolved: string       // why relPath is empty ('' while resolving or when resolved)
  color:   string
  context: string          // "SEQ010 SHOT020 · ANIM": the Keyframe source names
}) {
  const { tr } = useTr()
  const { t } = useI18n()
  const [latest, setLatest] = useState<{ file: string; kind: string } | null>(null)
  const [versions, setVersions] = useState<RefVersion[]>([])
  const [rev, setRev]       = useState(0)          // cache-buster: LIVE.* is overwritten in place
  const [dragOver, setDragOver] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [full, setFull]     = useState(false)
  const [listOpen, setListOpen] = useState(false)
  const [mediaError, setMediaError] = useState(false)
  // Version being watched (vNNN file), null = the latest. Session memory per zone,
  // so switching tabs keeps it; a restart comes back to the latest.
  const [viewing, setViewingState] = useState<string | null>(null)
  useEffect(() => { setViewingState(readSession<string | null>(viewKey(project, relPath)) ?? null); setListOpen(false) }, [project, relPath])
  const setViewing = (file: string | null) => {
    setViewingState(file); writeSession(viewKey(project, relPath), file); setMediaError(false)
  }

  const canUse = !!project && !!relPath
  // Shown (placeholder, drag hint, toast) when a drop can't land: never fail silently.
  const blockedReason = canUse ? '' : (unresolved || (project ? t('prod.refUnresolved') : t('prod.refNoProject')))

  const refresh = useCallback((): (() => void) | undefined => {
    if (!canUse) { setLatest(null); setVersions([]); return undefined }
    let ok = true
    api.getRefLatest(project, relPath)
      .then(r => { if (ok) setLatest(r.found && r.file && r.kind ? { file: r.file, kind: r.kind } : null) })
      .catch(() => { if (ok) setLatest(null) })
    api.getRefVersions(project, relPath)
      .then(r => { if (ok) setVersions(r.versions) })
      .catch(() => { if (ok) setVersions([]) })
    return () => { ok = false }
  }, [project, relPath, canUse])

  useEffect(() => refresh(), [refresh])

  const doUpload = useCallback(async (files: FileList | File[]) => {
    if (!canUse) { toast.error(blockedReason); return }
    const list = Array.from(files).filter(isAcceptedMedia)
    if (list.length === 0) { toast.error(tr('Formats acceptés : images et vidéos (pas d’audio)', 'Accepted formats: images and videos (no audio)')); return }
    setUploading(true)
    try {
      // Deposit sequentially so the version numbering stays deterministic.
      for (const f of list) await api.depositRef(project, relPath, f)
      setRev(v => v + 1)
      setViewing(null)                         // a new deposit is what you want to see
      refresh()
      notifyRefChange()
      toast.success(list.length > 1 ? tr(`${list.length} fichiers déposés`, `${list.length} files added`) : tr('Fichier déposé', 'File added'))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setUploading(false)
    }
  }, [project, relPath, canUse, blockedReason, refresh])   // eslint-disable-line react-hooks/exhaustive-deps

  // Always accept the drag inside the zone (A6): when dragover is not cancelled,
  // Chromium never fires drop, so an unresolved path used to make the drop vanish
  // with no feedback. The drop then explains why it can't land.
  const onDragOver = (e: React.DragEvent) => {
    e.preventDefault(); e.stopPropagation()
    e.dataTransfer.dropEffect = 'copy'
    if (!dragOver) setDragOver(true)
  }
  // Files without any image or video are left to the panel around, which publishes them.
  const onDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setDragOver(false)
    const files = [...e.dataTransfer.files]
    if (files.length && !files.some(isAcceptedMedia)) return
    e.stopPropagation()
    if (e.dataTransfer.files?.length) void doUpload(e.dataTransfer.files)
    else toast.error(t('prod.refNoFile'))
  }

  const newest = versions.find(v => v.latest) ?? null
  const watched = viewing ? versions.find(v => v.file === viewing) ?? null : null
  const lostVersion = !!viewing && versions.length > 0 && (!watched || !watched.available)
  // What the slot shows: the watched version, else LIVE.
  const shown = watched && watched.available
    ? { file: watched.file, kind: watched.kind, playable: watched.playable, version: watched.version, old: !watched.latest }
    : latest
      ? { file: latest.file, kind: latest.kind, playable: newest ? newest.playable : true, version: newest?.version ?? '', old: false }
      : null
  const unreadable = !!shown && (!shown.playable || mediaError)
  const nextVersion = `v${String((versions.reduce((m, v) => Math.max(m, Number(v.version.slice(1)) || 0), 0)) + 1).padStart(3, '0')}`

  const download = async () => {
    if (!shown) return
    const ext = shown.file.split('.').pop() ?? ''
    const suggested = `${relPath.split('/').pop() || 'ref'}_${shown.file}`
    const dest = await window.electronAPI?.saveFile?.(suggested, [
      { name: shown.kind === 'video' ? tr('Vidéo', 'Video') : 'Image', extensions: [ext] },
      { name: tr('Tous les fichiers', 'All files'), extensions: ['*'] },
    ])
    if (!dest) return
    try {
      await api.exportRef(project, relPath, shown.file, dest)
      toast.success(tr('Téléchargé', 'Downloaded'))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    }
  }

  // Per-version actions of the list: export a copy, set as LIVE (re-deposit), delete.
  const exportVersion = async (v: RefVersion) => {
    const ext = v.file.split('.').pop() ?? ''
    const dest = await window.electronAPI?.saveFile?.(`${relPath.split('/').pop() || 'ref'}_${v.file}`, [
      { name: v.kind === 'video' ? tr('Vidéo', 'Video') : 'Image', extensions: [ext] }, { name: tr('Tous les fichiers', 'All files'), extensions: ['*'] },
    ])
    if (!dest) return
    try { await api.exportRef(project, relPath, v.file, dest); toast.success(tr('Téléchargé', 'Downloaded')) }
    catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
  }
  const changed = () => { setRev(r => r + 1); refresh(); notifyRefChange() }
  const restoreVersion = async (v: RefVersion) => {
    try { await api.restoreRefVersion(project, relPath, v.file); setViewing(null); changed(); toast.success(tr(`${v.version} est la nouvelle dernière version`, `${v.version} is the new latest version`)) }
    catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
  }
  const deleteVersion = async (v: RefVersion) => {
    if (!window.confirm(tr(`Supprimer ${v.version} (${v.file}) ? Cette action est définitive.${v.latest ? '\nLa dernière version sera remplacée par la précédente.' : ''}`, `Delete ${v.version} (${v.file})? This cannot be undone.${v.latest ? '\nThe latest version will be replaced by the previous one.' : ''}`))) return
    try {
      await api.deleteRefVersion(project, relPath, v.file)
      if (viewing === v.file) setViewing(null)
      changed(); toast.success(tr(`${v.version} supprimée`, `${v.version} deleted`))
    } catch (e) { toast.error(e instanceof Error ? e.message : String(e)) }
  }

  const { settings } = useSettings()
  const openKeyframe = (file: string, version: string) => {
    const rel = `${relPath}/ref/${file}`
    void openInKeyframe(project, [{ rel_path: rel, label: `${context} · ${version || file}` }], {
      title: context,
      fallbackPath: expandFluxPath(`$FLUX/DOSSIER_PROJETS/${project}/${rel}`, settings?.workspace),
    })
  }

  const src = shown ? `${api.refFileUrl(project, relPath, shown.file)}&rev=${rev}` : ''

  return (
    <>
      <div
        className="task-media"
        onDragEnter={onDragOver}
        onDragOver={onDragOver}
        onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragOver(false) }}
        onDrop={onDrop}
      >
        <div
          style={{
            position: 'relative',
            borderRadius: shown ? '8px 8px 0 0' : 8,
            border: `1px ${shown ? 'solid' : 'dashed'} ${dragOver ? color : shown?.old ? 'var(--warn)' : 'var(--rule-2)'}`,
            background: dragOver ? `color-mix(in oklch, ${color} 12%, var(--paper))` : 'var(--paper)',
            overflow: 'hidden',
            flex: 1, minHeight: 0,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            cursor: shown && !unreadable ? 'pointer' : 'default',
          }}
          onClick={() => { if (shown && !unreadable) setFull(true) }}
          title={shown ? (unreadable ? '' : tr('Cliquer pour agrandir', 'Click to enlarge')) : tr('Glisse une image ou une vidéo ici', 'Drop an image or a video here')}
        >
          {shown && !unreadable ? (
            <>
              <HoverMedia key={src} src={src} kind={shown.kind} onError={() => setMediaError(true)} />
              <button
                onClick={e => { e.stopPropagation(); void download() }}
                title={tr('Télécharger', 'Download')}
                style={{
                  position: 'absolute', top: 6, right: 6, zIndex: 2,
                  width: 26, height: 26, borderRadius: 6, border: '1px solid var(--rule-2)',
                  background: 'color-mix(in oklch, var(--paper) 80%, transparent)',
                  color: 'var(--ink-2)', cursor: 'pointer',
                  display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
                  backdropFilter: 'blur(2px)',
                }}
              >
                <Download size={13} strokeWidth={1.75} />
              </button>
            </>
          ) : shown ? (
            <div style={_placeholder}>
              <Film size={18} strokeWidth={1.5} />
              <span>{tr('Format non lisible dans FLUX (', 'Format not readable in FLUX (')}{shown.file.split('.').pop()})</span>
              <button style={_stripBtn} onClick={e => { e.stopPropagation(); openKeyframe(shown.file, shown.version) }}>
                <Clapperboard size={11} strokeWidth={1.75} /> {tr('Ouvrir dans Keyframe Pro', 'Open in Keyframe Pro')}
              </button>
            </div>
          ) : fallbackImage ? (
            <img src={fallbackImage} alt="" />
          ) : (
            <div style={_placeholder}>
              <div style={{ display: 'flex', gap: 6 }}>
                <ImageIcon size={16} strokeWidth={1.5} />
                <Film size={16} strokeWidth={1.5} />
              </div>
              {canUse
                ? <span>{tr('Glisse une image ou une vidéo', 'Drop an image or a video')}</span>
                : <span style={{ color: 'var(--warn)', textAlign: 'center' }}>{blockedReason}</span>}
            </div>
          )}
          {uploading && <div style={_dropHint}>{tr('Envoi…', 'Sending…')}</div>}
          {dragOver && <div style={_dropHint}>{!canUse ? blockedReason : shown ? tr(`Déposer : nouvelle version ${nextVersion}`, `Drop: new version ${nextVersion}`) : tr('Déposer pour créer v001', 'Drop to create v001')}</div>}
        </div>

        {/* Strip under the media: which version, the way back, the version list, Keyframe. */}
        {(shown || lostVersion) && (
          <div style={{
            display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap',
            padding: '5px 8px', border: `1px solid ${shown?.old || lostVersion ? 'var(--warn)' : 'var(--rule-2)'}`, borderTop: 'none',
            borderRadius: listOpen ? 0 : '0 0 8px 8px',
            background: shown?.old || lostVersion ? 'color-mix(in oklch, var(--warn) 10%, var(--paper-2))' : 'var(--paper-2)',
            fontSize: 11, color: 'var(--ink-2)',
          }}>
            {lostVersion ? (
              <span style={{ color: 'var(--warn)', fontWeight: 600 }}>Version {watched?.version ?? viewing} inaccessible</span>
            ) : shown && (
              <>
                <span style={{ fontFamily: 'var(--mono)', fontWeight: 700, color: shown.old ? 'var(--warn)' : 'var(--ink)' }}>{shown.version || 'LIVE'}</span>
                <span style={{ color: 'var(--ink-4)' }}>{shown.old ? tr('ancienne version', 'old version') : tr('dernière version', 'latest version')}</span>
              </>
            )}
            {(shown?.old || lostVersion) && (
              <button style={{ ..._stripBtn, borderColor: 'var(--warn)' }} onClick={() => setViewing(null)} title={tr('Revenir à la dernière version', 'Back to the latest version')}>
                <RotateCcw size={10} strokeWidth={2} /> {tr('Dernière version', 'Latest version')}
              </button>
            )}
            <span style={{ flex: 1 }} />
            {versions.length > 0 && (
              <button style={_stripBtn} aria-expanded={listOpen} onClick={() => setListOpen(o => !o)}
                title={tr('Voir les autres versions de cette zone', 'See the other versions of this area')}>
                <History size={10} strokeWidth={2} /> Versions ({versions.length})
              </button>
            )}
            {shown && shown.kind === 'video' && (
              <button style={_stripBtn} onClick={() => openKeyframe(shown.file, shown.version)}
                title={tr('Ouvrir dans Keyframe Pro, avec les autres versions du dossier', 'Open in Keyframe Pro, with the other versions of the folder')}>
                <Clapperboard size={10} strokeWidth={2} /> Keyframe
              </button>
            )}
          </div>
        )}
        {listOpen && versions.length > 0 && (
          <VersionList
            project={project} relPath={relPath} versions={versions}
            current={watched?.file ?? newest?.file ?? ''}
            onPick={v => { setViewing(v.latest ? null : v.file); setListOpen(false) }}
            onKeyframe={v => openKeyframe(v.file, v.version)}
            onExport={v => void exportVersion(v)}
            onRestore={v => void restoreVersion(v)}
            onDelete={v => void deleteVersion(v)}
            onClose={() => setListOpen(false)}
          />
        )}
      </div>

      {full && shown && !unreadable && (
        <FullscreenMedia src={src} kind={shown.kind} onClose={() => setFull(false)} />
      )}
    </>
  )
}

// Every version of the zone, newest first. Arrow keys move, Enter watches, Escape closes.
function VersionList({ project, relPath, versions, current, onPick, onKeyframe, onExport, onRestore, onDelete, onClose }: {
  project:    string
  relPath:    string
  versions:   RefVersion[]
  current:    string
  onPick:     (v: RefVersion) => void
  onKeyframe: (v: RefVersion) => void
  onExport:   (v: RefVersion) => void
  onRestore:  (v: RefVersion) => void
  onDelete:   (v: RefVersion) => void
  onClose:    () => void
}) {
  const { tr } = useTr()
  const listRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    const el = listRef.current?.querySelector<HTMLButtonElement>('[data-current="true"]') ?? listRef.current?.querySelector<HTMLButtonElement>('button[data-row]')
    el?.focus()
  }, [])
  const onKey = (e: React.KeyboardEvent) => {
    const rows = [...(listRef.current?.querySelectorAll<HTMLButtonElement>('button[data-row]') ?? [])]
    const i = rows.indexOf(document.activeElement as HTMLButtonElement)
    if (e.key === 'ArrowDown') { e.preventDefault(); rows[Math.min(rows.length - 1, i + 1)]?.focus() }
    else if (e.key === 'ArrowUp') { e.preventDefault(); rows[Math.max(0, i - 1)]?.focus() }
    else if (e.key === 'Escape') { e.preventDefault(); onClose() }
  }
  return (
    <div ref={listRef} role="listbox" aria-label="Versions" onKeyDown={onKey} style={{
      border: '1px solid var(--rule-2)', borderTop: 'none', borderRadius: '0 0 8px 8px',
      background: 'var(--paper)', maxHeight: 260, overflowY: 'auto', padding: 4,
    }}>
      {versions.map(v => {
        const isCurrent = v.file === current
        const status = !v.available ? 'Inaccessible' : !v.playable ? tr('Non lisible ici', 'Not readable here') : v.latest ? tr('Dernière', 'Latest') : ''
        return (
          <div key={v.file} style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            <button
              data-row role="option" aria-selected={isCurrent} data-current={isCurrent}
              disabled={!v.available}
              onClick={() => onPick(v)}
              style={{
                flex: 1, minWidth: 0, display: 'flex', alignItems: 'center', gap: 8, padding: 4,
                borderRadius: 5, border: `1px solid ${isCurrent ? 'var(--rule-3)' : 'transparent'}`,
                background: isCurrent ? 'var(--accent-soft)' : 'transparent', textAlign: 'left',
                cursor: v.available ? 'pointer' : 'not-allowed', opacity: v.available ? 1 : 0.55, color: 'var(--ink)',
              }}
            >
              <VersionThumb src={v.available && v.playable ? api.refFileUrl(project, relPath, v.file) : ''} kind={v.kind} />
              <span style={{ display: 'flex', flexDirection: 'column', minWidth: 0, flex: 1 }}>
                <span style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ fontFamily: 'var(--mono)', fontSize: 11, fontWeight: 700 }}>{v.version}</span>
                  {status && <span style={{ ..._chip, color: v.latest && v.available ? 'var(--ok)' : 'var(--warn)' }}>{status}</span>}
                  {isCurrent && <span style={{ ..._chip, color: 'var(--accent-hi)' }}>{tr('affichée', 'shown')}</span>}
                </span>
                <span style={{ fontSize: 10.5, color: 'var(--ink-4)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {v.logged ? `${v.user || '?'} · ${v.date} ${v.time}` : tr('avant le journal (auteur et date inconnus)', 'before the log (author and date unknown)')}
                  {v.source_name ? ` · ${v.source_name}` : ''}
                </span>
              </span>
            </button>
            {v.available && v.kind === 'video' && (
              <button style={_miniIconBtn} title={tr('Ouvrir cette version dans Keyframe Pro', 'Open this version in Keyframe Pro')} onClick={() => onKeyframe(v)}>
                <Clapperboard size={9} strokeWidth={1.75} />
              </button>
            )}
            {v.available && (
              <>
                <button style={_miniIconBtn} title={tr('Exporter cette version', 'Export this version')} onClick={() => onExport(v)}>
                  <Download size={9} strokeWidth={1.75} />
                </button>
                {!v.latest && (
                  <button style={_miniIconBtn} title={tr('Définir comme dernière version (copie en nouvelle version)', 'Set as latest version (copied as a new version)')} onClick={() => onRestore(v)}>
                    <RotateCcw size={9} strokeWidth={1.75} />
                  </button>
                )}
                <button style={_miniIconBtn} title={tr('Supprimer cette version', 'Delete this version')} onClick={() => onDelete(v)}>
                  <Trash2 size={9} strokeWidth={1.75} />
                </button>
              </>
            )}
          </div>
        )
      })}
    </div>
  )
}

// First frame of a video (metadata only) or the image; an icon when not shown here.
function VersionThumb({ src, kind }: { src: string; kind: string }) {
  const box: React.CSSProperties = {
    width: 56, height: 32, borderRadius: 3, flexShrink: 0, background: '#000', overflow: 'hidden',
    display: 'inline-flex', alignItems: 'center', justifyContent: 'center', color: 'var(--ink-4)',
  }
  if (!src) return <span style={{ ...box, background: 'var(--paper-2)' }}>{kind === 'video' ? <Film size={12} /> : <ImageIcon size={12} />}</span>
  return kind === 'video'
    ? <video src={`${src}#t=0.1`} muted preload="metadata" style={{ ...box, objectFit: 'cover' }} />
    : <img src={src} alt="" style={{ ...box, objectFit: 'cover' }} />
}

// Video plays on hover only (muted / looping / no controls); images just show.
function HoverMedia({ src, kind, onError }: { src: string; kind: string; onError?: () => void }) {
  const { tr } = useTr()
  const videoRef = useRef<HTMLVideoElement | null>(null)
  if (kind === 'video') {
    return (
      <video
        ref={videoRef}
        src={src}
        onError={onError}
        muted loop playsInline preload="metadata"
        onMouseEnter={() => { void videoRef.current?.play().catch(() => {}) }}
        onMouseLeave={() => { const v = videoRef.current; if (v) { v.pause(); v.currentTime = 0 } }}
        style={{ width: '100%', height: '100%', objectFit: 'contain', background: '#000', display: 'block' }}
      />
    )
  }
  return (
    <img src={src} alt={tr('référence', 'reference')} onError={onError}
         style={{ width: '100%', height: '100%', objectFit: 'contain', display: 'block' }} />
  )
}

// Full-screen overlay: greyed backdrop; the media fills the interface. Clicking
// outside the media minimises. Video autoplays muted + loops (no controls).
function FullscreenMedia({ src, kind, onClose }: { src: string; kind: string; onClose: () => void }) {
  const { tr } = useTr()
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [onClose])
  return (
    <div
      onClick={onClose}
      style={{
        position: 'fixed', inset: 0, zIndex: 3000,
        background: 'rgba(0,0,0,0.72)',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: 40,
      }}
    >
      {kind === 'video' ? (
        <video
          src={src} autoPlay muted loop playsInline
          onClick={e => e.stopPropagation()}
          style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', boxShadow: 'var(--shadow)' }}
        />
      ) : (
        <img
          src={src} alt={tr('référence', 'reference')}
          onClick={e => e.stopPropagation()}
          style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', boxShadow: 'var(--shadow)' }}
        />
      )}
      <button onClick={onClose} title={tr('Fermer (Échap)', 'Close (Esc)')} style={{
        position: 'fixed', top: 18, right: 18, width: 34, height: 34, borderRadius: 8,
        border: '1px solid var(--rule-2)', background: 'var(--paper)', color: 'var(--ink-2)',
        cursor: 'pointer', display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
      }}>
        <X size={16} strokeWidth={1.75} />
      </button>
    </div>
  )
}

const _placeholder: React.CSSProperties = {
  display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6,
  color: 'var(--ink-4)', fontSize: 11, padding: 12, textAlign: 'center',
}
const _stripBtn: React.CSSProperties = {
  display: 'inline-flex', alignItems: 'center', gap: 4, height: 20, padding: '0 7px',
  borderRadius: 4, border: '1px solid var(--rule-2)', background: 'var(--paper)',
  color: 'var(--ink-2)', fontSize: 11, cursor: 'pointer', whiteSpace: 'nowrap',
}
const _chip: React.CSSProperties = {
  fontFamily: 'var(--mono)', fontSize: 10, fontWeight: 700, letterSpacing: '0.05em',
  textTransform: 'uppercase',
}
const _dropHint: React.CSSProperties = {
  position: 'absolute', inset: 0, zIndex: 3, pointerEvents: 'none',
  display: 'flex', alignItems: 'center', justifyContent: 'center',
  background: 'color-mix(in oklch, var(--paper) 55%, transparent)',
  color: 'var(--ink)', fontSize: 11, fontWeight: 600, textAlign: 'center', padding: 12,
}

// ── local atoms ──────────────────────────────────────────────────────────────
const _textarea: React.CSSProperties = {
  width: '100%', background: 'var(--paper)', color: 'var(--ink)',
  border: '1px solid var(--rule-2)', borderRadius: 5,
  padding: '6px 8px', fontSize: 11, fontFamily: 'var(--sans)',
  outline: 'none', resize: 'vertical', minHeight: 60,
}
const _input: React.CSSProperties = {
  background: 'var(--paper)', color: 'var(--ink)',
  border: '1px solid var(--rule-2)', borderRadius: 5,
  padding: '4px 8px', fontSize: 11, fontFamily: 'var(--mono)',
  outline: 'none',
}
const _tag: React.CSSProperties = {
  display: 'inline-flex', alignItems: 'center', gap: 4,
  padding: '2px 7px', borderRadius: 999,
  border: '1px solid var(--rule-2)', background: 'var(--paper-2)',
  color: 'var(--ink-2)', fontSize: 10.5, fontFamily: 'var(--mono)',
  letterSpacing: '0.05em',
}
const _miniIconBtn: React.CSSProperties = {
  width: 20, height: 20, borderRadius: 3, border: '1px solid var(--rule-2)',
  background: 'var(--paper-2)', color: 'var(--ink-3)', cursor: 'pointer',
  display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
}

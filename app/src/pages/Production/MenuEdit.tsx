// MenuEdit — contextual right-side panel. Branches on the current selection
// (nothing / asset / group) and on which category is currently entered.

import { useEffect, useMemo, useState } from 'react'
import type { CSSProperties } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Check, Clapperboard, Copy, FolderOpen, FolderPlus, Lock, LockOpen, Plus, Trash2, X } from 'lucide-react'
import { api } from '../../api/client'
import { useSettings } from '../../hooks/useSettings'
import { productionSync } from '../../hooks/useProduction'
import { useI18n, useTr } from '../../i18n'
import { useProfile } from '../../hooks/useProfile'
import { useProject } from '../../ProjectContext'
import type {
  ProductionAsset as Asset,
  CastingLink, ProductionAssetGroup, ProductionPublish,
  ProductionLock, ProductionSequence, ProductionShot,
  ProductionState, ProductionStep,
} from '../../types'
import { TYPE_ORDER, defaultSeqColor, expandFluxPath, shotColorFromSeqColor } from './util'
import { assetDisplayType } from './tableRows'
import { ProdBtn } from './ProdButtons'
import { SlideToConfirm } from '../../components/shared/SlideToConfirm'
import type { Selection } from './Production'
import { SEQ_PADDING, SHOT_PADDING, formatNumber, formatToken } from '../../lib/fluxNaming'

interface Props {
  project:         string
  state:           ProductionState
  setState:        (patch: (prev: ProductionState) => ProductionState) => void
  selection:       Selection
  setSelection:    (s: Selection) => void
  mode:            'asset' | 'shot'
  activeCategory:  string | null
  publishesByTask: Record<string, ProductionPublish[]>
  sequencesOnDisk?: Set<string>
  shotsOnDisk?:    Set<string>              // "010|0020" (seq|shot)
}

const nid = (prefix: string) => `${prefix}_${Math.random().toString(36).slice(2, 12)}`

// ── delete = archive flow (asset / seq / shot) ───────────────────────────────
// Deleting a disk-backed entity never hard-deletes: it moves the folder into
// <project>/ARCHIVE/<timestamp>/ then removes the logical entity. A confirmation
// is ALWAYS shown (team spec); when the folder is non-empty it states how
// many files will be moved. Cancel does nothing. If the folder is a ghost
// (nothing on disk) we skip the move and just drop the logical entity.
type ArchiveDescriptor =
  | { kind: 'asset'; type: string; name: string }
  | { kind: 'seq';   seq: string }
  | { kind: 'shot';  seq: string; shot: string }

function descToParams(d: ArchiveDescriptor) {
  if (d.kind === 'asset') return { kind: 'asset' as const, type: d.type, name: d.name }
  if (d.kind === 'seq')   return { kind: 'seq' as const, seq: d.seq }
  return { kind: 'shot' as const, seq: d.seq, shot: d.shot }
}

interface PendingArchive {
  desc:      ArchiveDescriptor
  label:     string
  info:      { rel_path: string; exists: boolean; file_count: number } | null
  onRemoved: () => void
  busy:      boolean
}

// Deleting a sequence / shot and unlocking ask for a slide to confirm (2026-10-09,
// was typing Understand). The unlock still sends this phrase: the backend guard
// (bricks/flux_production core/locks.py UNLOCK_PHRASE) checks it.
export const UNLOCK_PHRASE = 'Understand'

// Open a Production entity's folder in the Folder Manager (B1, 2026-09-28).
// The folder is resolved by the backend (SEQ / SHOT tokens, else shot/<SEQ>/<SHOT>),
// then handed to the Folder Manager through its existing `openPath` deep link.
function useOpenEntityFolder(project: string) {
  const { tr } = useTr()
  const navigate = useNavigate()
  const { settings } = useSettings()
  return async (desc: ArchiveDescriptor, label: string) => {
    try {
      const info = await api.getEntityFolder(project, descToParams(desc), { count: false })
      if (!info.rel_path || !info.exists) {
        toast.error(tr(`Pas de dossier sur le disque pour ${label}`, `No folder on disk for ${label}`))
        return
      }
      const abs = expandFluxPath(`$FLUX/DOSSIER_PROJETS/${project}/${info.rel_path}`, settings?.workspace)
      navigate('/projects', { state: { openPath: abs } })
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    }
  }
}

export function useArchiveDelete(project: string) {
  const [pending, setPending] = useState<PendingArchive | null>(null)

  const request = (desc: ArchiveDescriptor, label: string, onRemoved: () => void) => {
    setPending({ desc, label, info: null, onRemoved, busy: false })
    api.getEntityFolder(project, descToParams(desc))
      .then(info => setPending(p => (p ? { ...p, info } : p)))
      .catch(() => setPending(p => (p ? { ...p, info: { rel_path: '', exists: false, file_count: 0 } } : p)))
  }

  const cancel = () => setPending(null)

  const confirm = async () => {
    if (!pending) return
    setPending(p => (p ? { ...p, busy: true } : p))
    const { desc, info } = pending
    try {
      if (desc.kind === 'asset') {
        if (info?.exists && info.rel_path) await api.archiveEntity(project, info.rel_path)
      } else {
        // Server-side: folders (shot + comp / lighting) archived, tokens dropped and the
        // entity removed from production.json with a tombstone, so neither an old
        // publish nor a stale save brings the folder back.
        await api.deleteSeqShot(project, desc.kind, desc.seq, desc.kind === 'shot' ? desc.shot : '')
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
      setPending(p => (p ? { ...p, busy: false } : p))
      return
    }
    pending.onRemoved()
    setPending(null)
  }

  const modal = pending ? (
    <ArchiveConfirm
      label={pending.label} info={pending.info} busy={pending.busy}
      slide={pending.desc.kind !== 'asset'}
      onCancel={cancel} onConfirm={confirm}
    />
  ) : null

  return { request, modal }
}

// Number of a sequence / shot: typed freely, applied once on Enter or blur (a rename
// moves folders on disk, never one per keystroke). Escape restores the current number.
// 2026-10-01: a seq / shot number is typed as a main number (3 digits) and an
// optional secondary digit: 1 -> 0010, 2 -> 0020, 1 + 5 -> 0015 (slotted in between).
const composeNum = (main: string, sub: string): number =>
  (parseInt(main || '0', 10) || 0) * NUM_STEP + (parseInt(sub || '0', 10) || 0)
const splitNum = (n: number): [string, string] =>
  Number.isNaN(n) ? ['', ''] : [String(Math.floor(n / NUM_STEP)), n % NUM_STEP ? String(n % NUM_STEP) : '']

function SplitNumInputs({ main, sub, setMain, setSub, onEnter, onEscape, busy }: {
  main: string; sub: string
  setMain: (v: string) => void; setSub: (v: string) => void
  onEnter?: () => void; onEscape?: () => void; busy?: boolean
}) {
  const { tr } = useTr()
  const keys = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') onEnter?.()
    if (e.key === 'Escape') onEscape?.()
  }
  return (
    <>
      <input value={main} disabled={busy} maxLength={3} placeholder="N°" title={tr('Numéro (3 chiffres) : 1 -> 0010', 'Number (3 digits): 1 -> 0010')}
             onChange={e => setMain(e.target.value.replace(/[^0-9]/g, '').slice(0, 3))} onKeyDown={keys}
             style={{ ..._input, width: 52 }} />
      <input value={sub} disabled={busy} maxLength={1} placeholder="+" title={tr('Numéro secondaire (1 chiffre) : 1 et 5 -> 0015', 'Secondary number (1 digit): 1 and 5 -> 0015')}
             onChange={e => setSub(e.target.value.replace(/[^0-9]/g, '').slice(0, 1))} onKeyDown={keys}
             style={{ ..._input, width: 30, textAlign: 'center' }} />
    </>
  )
}

/** Rename field: the two inputs commit together when the focus leaves both (or Enter). */
function SplitNumberField({ value, onCommit, busy }: {
  value: number
  onCommit: (n: number) => Promise<boolean>
  busy?: boolean
}) {
  const [m0, s0] = splitNum(value)
  const [main, setMain] = useState(m0)
  const [sub, setSub] = useState(s0)
  useEffect(() => { setMain(m0); setSub(s0) }, [m0, s0])
  const reset = () => { setMain(m0); setSub(s0) }
  const commit = async () => {
    const n = composeNum(main, sub)
    if (!main || n <= 0 || n === value) { reset(); return }
    if (!(await onCommit(n))) reset()
  }
  return (
    <div style={{ display: 'flex', gap: 4 }}
         onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) void commit() }}>
      <SplitNumInputs main={main} sub={sub} setMain={setMain} setSub={setSub} busy={busy}
                      onEnter={() => (document.activeElement as HTMLElement | null)?.blur()}
                      onEscape={() => { reset(); (document.activeElement as HTMLElement | null)?.blur() }} />
    </div>
  )
}

function ArchiveConfirm({ label, info, busy, slide, onCancel, onConfirm }: {
  label:     string
  info:      { rel_path: string; exists: boolean; file_count: number } | null
  busy:      boolean
  slide:     boolean                 // seq / shot: slide to confirm instead of a button
  onCancel:  () => void
  onConfirm: () => Promise<void>
}) {
  const { tr } = useTr()
  const { t } = useI18n()
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel() }
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [onCancel])

  const analyzing = info === null
  const count = info?.file_count ?? 0
  const nonEmpty = !!info?.exists && count > 0
  const canConfirm = !busy && !analyzing

  return (
    <div
      onClick={e => { if (e.target === e.currentTarget) onCancel() }}
      style={{
        position: 'fixed', inset: 0, zIndex: 3000, background: 'rgba(0,0,0,0.55)',
        display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 24,
      }}
    >
      <div style={{
        width: 360, maxWidth: '92vw',
        background: 'var(--paper)', border: '1px solid var(--rule-2)', borderRadius: 12,
        boxShadow: 'var(--shadow)', padding: '18px 18px 14px',
      }}>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8,
          fontSize: 13, fontWeight: 600, color: 'var(--ink)',
        }}>
          <Trash2 size={15} strokeWidth={1.9} color="var(--err)" />
          {tr('Archiver', 'Archive')} {label} ?
        </div>
        <div style={{ fontSize: 11, color: 'var(--ink-3)', marginBottom: slide ? 12 : 16, lineHeight: 1.5 }}>
          {analyzing
            ? tr('Analyse du dossier…', 'Scanning the folder…')
            : nonEmpty
              ? tr(`Ce dossier contient ${count} fichier${count > 1 ? 's' : ''}. Il sera déplacé vers ARCHIVE/ (récupérable), pas supprimé.`, `This folder contains ${count} file${count > 1 ? 's' : ''}. It will be moved to ARCHIVE/ (recoverable), not deleted.`)
              : info?.exists
                ? tr('Le dossier (vide) sera déplacé vers ARCHIVE/.', 'The (empty) folder will be moved to ARCHIVE/.')
                : tr("Aucun dossier sur disque : seule l'entrée logique sera retirée.", 'No folder on disk: only the logical entry will be removed.')}
          {slide && !analyzing && tr(' Ses autres dossiers (comp, et lighting pour une séquence) partent aussi dans ARCHIVE/.', ' Its other folders (comp, and lighting for a sequence) also go to ARCHIVE/.')}
        </div>
        {slide && (
          <div style={{ marginBottom: 14 }}>
            <SlideToConfirm width="fill" height={40} tone="danger" disabled={!canConfirm}
              label={busy ? tr('Archivage…', 'Archiving…') : t('confirm.slideToArchive')} onConfirm={onConfirm} />
          </div>
        )}
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <ProdBtn variant="ghost" size="sm" onClick={onCancel} disabled={busy}>{tr('Annuler', 'Cancel')}</ProdBtn>
          {!slide && (
            <ProdBtn variant="danger" size="sm" onClick={() => { void onConfirm() }} disabled={!canConfirm}>
              <Trash2 size={10} strokeWidth={1.75} /> {busy ? tr('Archivage…', 'Archiving…') : tr('Archiver', 'Archive')}
            </ProdBtn>
          )}
        </div>
      </div>
    </div>
  )
}

// Lock of a sequence / shot (2026-09-30): anyone locks in one click, unlocking asks
// for a slide to confirm (2026-10-09). A locked record cannot be edited, renamed or deleted (the backend
// enforces it too); task progress and comments stay open.
const _lockedFieldset: CSSProperties = { border: 0, padding: 0, margin: 0, minWidth: 0 }

function LockControl({ project, kind, seqName, shotName, own, inherited, onChange }: {
  project:   string
  kind:      'seq' | 'shot'
  seqName:   string
  shotName:  string
  own:       ProductionLock | undefined          // lock of this record
  inherited: ProductionLock | undefined          // lock of its sequence (shots only)
  onChange:  (lock: ProductionLock | undefined) => void
}) {
  const { tr } = useTr()
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const { t } = useI18n()
  const call = async (locked: boolean, phrase = '') => {
    setBusy(true)
    try {
      const r = await api.lockSeqShot(project, kind, seqName, shotName, locked, phrase)
      onChange(r.locked ?? undefined)
      setAsking(false)
      toast.success(locked ? tr(`${shotName || seqName} verrouillé`, `${shotName || seqName} locked`) : tr(`${shotName || seqName} déverrouillé`, `${shotName || seqName} unlocked`))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }
  if (inherited && !own) {
    return (
      <div style={{ ..._lbl, marginTop: 6, textTransform: 'none', letterSpacing: 0, display: 'flex', gap: 6, alignItems: 'center' }}>
        <Lock size={11} strokeWidth={1.9} /> {tr('Verrouillé avec sa séquence', 'Locked with its sequence')} {seqName} ({inherited.by})
      </div>
    )
  }
  if (!own) {
    return (
      <ProdBtn full variant="ghost" onClick={() => { void call(true) }} disabled={busy} style={{ marginTop: 6 }}>
        <Lock size={11} strokeWidth={1.75} /> {tr('Verrouiller', 'Lock')}
      </ProdBtn>
    )
  }
  return (
    <div style={{ marginTop: 6 }}>
      <div style={{ ..._lbl, textTransform: 'none', letterSpacing: 0, display: 'flex', gap: 6, alignItems: 'center' }}>
        <Lock size={11} strokeWidth={1.9} /> {tr('Verrouillé par', 'Locked by')} {own.by}
      </div>
      {!asking ? (
        <ProdBtn full variant="ghost" onClick={() => setAsking(true)} style={{ marginTop: 6 }}>
          <LockOpen size={11} strokeWidth={1.75} /> {tr('Déverrouiller', 'Unlock')}
        </ProdBtn>
      ) : (
        <div style={{ display: 'flex', gap: 6, marginTop: 6, alignItems: 'center' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <SlideToConfirm width="fill" height={34} label={t('confirm.slideToUnlock')} disabled={busy}
              onConfirm={() => call(false, UNLOCK_PHRASE)} />
          </div>
          <ProdBtn variant="ghost" size="sm" onClick={() => setAsking(false)} disabled={busy} title={tr('Annuler', 'Cancel')}>
            <X size={10} strokeWidth={1.75} />
          </ProdBtn>
        </div>
      )}
    </div>
  )
}

export function MenuEdit({
  project, state, setState, selection, setSelection, mode,
  activeCategory, publishesByTask,
}: Props) {
  const { tr } = useTr()
  // Asset steps of the project (defaults + custom in tokens.json).
  const [projectTaskTokens, setProjectTaskTokens] = useState<string[]>([])
  useEffect(() => {
    let alive = true
    api.getTokens(project)
      .then(r => { if (alive) setProjectTaskTokens([...(r.tokens?.step ?? [])].sort()) })
      .catch(() => { if (alive) setProjectTaskTokens([]) })
    return () => { alive = false }
  }, [project])

  const selectedAsset = selection.kind === 'asset'
    ? state.assets.find(a => a.id === selection.id) ?? null
    : null
  const selectedGroup = selection.kind === 'group'
    ? state.asset_groups.find(g => g.id === selection.id) ?? null
    : null
  const selectedSeq = selection.kind === 'seq'
    ? state.sequences.find(s => s.id === selection.id) ?? null
    : null
  const selectedShot = selection.kind === 'shot'
    ? state.shots.find(s => s.id === selection.id) ?? null
    : null

  // Shot steps of the project (tokens.json step_shot).
  const [shotStepTokens, setShotStepTokens] = useState<string[]>([])
  useEffect(() => {
    let alive = true
    if (mode !== 'shot') return () => { alive = false }
    api.getTokens(project)
      .then(r => {
        if (!alive) return
        const shotTokens = [...(r.tokens?.step_shot ?? [])].sort()
        setShotStepTokens(shotTokens)
      })
      .catch(() => { if (alive) setShotStepTokens([]) })
    return () => { alive = false }
  }, [project, mode])

  return (
    <div style={{ display: 'flex', flexDirection: 'column' }}>
      <div style={{ padding: '10px 12px 6px', borderBottom: '1px solid var(--rule)' }}>
        <div className="cap" style={{ fontSize: 10.5, letterSpacing: '0.09em', color: 'var(--ink-3)' }}>{tr('Modifier', 'Edit')}</div>
      </div>

      {mode === 'asset' && selection.kind === 'none' && (
        <CreateSection
          setState={setState}
          setSelection={setSelection}
          activeCategory={activeCategory}
        />
      )}

      {mode === 'asset' && selectedAsset && (
        <AssetSection
          project={project}
          asset={selectedAsset}
          state={state}
          setState={setState}
          setSelection={setSelection}
          projectTaskTokens={projectTaskTokens}
          publishesByTask={publishesByTask}
        />
      )}

      {mode === 'asset' && selectedGroup && (
        <GroupSection group={selectedGroup} setState={setState} setSelection={setSelection} />
      )}

      {mode === 'shot' && selection.kind === 'none' && (
        <ShotCreateSection setState={setState} setSelection={setSelection} state={state} />
      )}

      {mode === 'shot' && selectedSeq && (
        <SeqSection
          project={project}
          seq={selectedSeq}
          state={state}
          setState={setState}
          setSelection={setSelection}
          shotStepTokens={shotStepTokens}
        />
      )}

      {mode === 'shot' && selectedShot && (
        <ShotSection
          project={project}
          shot={selectedShot}
          state={state}
          setState={setState}
          setSelection={setSelection}
          shotStepTokens={shotStepTokens}
        />
      )}
    </div>
  )
}

// ── create asset / group ─────────────────────────────────────────────────────
function CreateSection({ setState, setSelection, activeCategory }: {
  setState:       (patch: (prev: ProductionState) => ProductionState) => void
  setSelection:   (s: Selection) => void
  activeCategory: string | null
}) {
  const { t } = useI18n()
  const profile = useProfile(useProject().project)
  const [cls, setCls] = useState<string>(activeCategory ?? 'char')
  useEffect(() => { if (activeCategory) setCls(activeCategory) }, [activeCategory])

  const [name, setName]           = useState('')
  const [groupName, setGroupName] = useState('')

  const createAsset = () => {
    const n = formatToken(name)
    if (!n) return
    const id = nid('asset')
    setState(prev => ({
      ...prev,
      assets: [...prev.assets, {
        id, type: cls, name: n, group_id: null,
        order: prev.assets.length, origin: 'user',
        steps: [], step_details: {},
      }],
    }))
    setSelection({ kind: 'asset', id })
    setName('')
  }

  const createGroup = () => {
    const n = formatToken(groupName)
    if (!n) return
    const id = nid('g')
    setState(prev => ({
      ...prev,
      asset_groups: [...prev.asset_groups, {
        id, type: cls, name: n, order: prev.asset_groups.length,
      }],
    }))
    setSelection({ kind: 'group', id })
    setGroupName('')
  }

  return (
    <>
      <div style={_pad}>
        <div style={_lbl}>{t('prod.newAsset')}</div>
        {!activeCategory && (
          <select value={cls} onChange={e => setCls(e.target.value)} style={{ ..._input, marginBottom: 6, width: '100%' }}>
            {TYPE_ORDER.map(c => <option key={c} value={c}>{profile.plural('type', c)}</option>)}
          </select>
        )}
        {activeCategory && (
          <div style={{
            display: 'inline-flex', alignItems: 'center', gap: 6, marginBottom: 6,
            padding: '4px 10px', borderRadius: 5,
            background: profile.color('type', activeCategory), color: 'var(--paper)',
            fontFamily: 'var(--sans)', fontSize: 11, fontWeight: 600, letterSpacing: '0.04em',
          }}>
            <span style={{ width: 5, height: 5, borderRadius: '50%', background: 'var(--paper)' }} />
            {profile.plural('type', activeCategory)}
          </div>
        )}
        <input
          value={name}
          onChange={e => setName(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') createAsset() }}
          style={{ ..._input, width: '100%' }}
        />
        <ProdBtn full onClick={createAsset} style={{ marginTop: 6 }}>
          <Plus size={12} strokeWidth={2} /> {t('prod.newAsset')}
        </ProdBtn>
      </div>

      <div style={_pad}>
        <div style={_lbl}>{t('prod.newGroup')}</div>
        <input
          value={groupName}
          onChange={e => setGroupName(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') createGroup() }}
          style={{ ..._input, width: '100%' }}
        />
        <ProdBtn full variant="ghost" onClick={createGroup} style={{ marginTop: 6 }}>
          <FolderPlus size={11} strokeWidth={1.75} /> {t('prod.newGroup')}
        </ProdBtn>
      </div>
    </>
  )
}

// ── asset actions ────────────────────────────────────────────────────────────
function AssetSection({ project, asset, state, setState, setSelection, projectTaskTokens, publishesByTask }: {
  project:           string
  asset:             Asset
  state:             ProductionState
  setState:          (patch: (prev: ProductionState) => ProductionState) => void
  setSelection:      (s: Selection) => void
  projectTaskTokens: string[]
  publishesByTask:   Record<string, ProductionPublish[]>
}) {
  const { t } = useI18n()
  const [taskName, setTaskName] = useState('')
  const [subtask, setSubtask]   = useState('')

  // Suggestions for the task field: every task value seen across the project on any
  // step whose name (or step_tokens) matches the one being typed.
  // Falls back to *all* known tasks when the step name is empty.
  const subtaskSuggestions = useMemo(() => {
    const wanted = formatToken(taskName)
    const bag = new Set<string>()
    for (const a of state.assets) {
      for (const tk of a.steps) {
        const matches = !wanted || tk.name === wanted || tk.step_tokens.includes(wanted)
        if (matches) tk.known_tasks.forEach(v => bag.add(v))
      }
    }
    // Also mine the task of any live publish of that step (publishes_by_step).
    for (const bucket of Object.values(publishesByTask)) {
      for (const p of bucket) {
        if (!wanted || p.step === wanted) {
          if (p.task) bag.add(p.task)
        }
      }
    }
    return [...bag].sort()
  }, [taskName, state.assets, publishesByTask])

  const { tr } = useTr()
  // Typed freely, applied once on Enter or blur: a rename also moves the folder on disk.
  const [nameDraft, setNameDraft] = useState(asset.name)
  const [renaming, setRenaming] = useState(false)
  useEffect(() => setNameDraft(asset.name), [asset.name])
  const rename = async () => {
    const newName = nameDraft.trim()
    if (renaming || newName === asset.name) return
    if (!newName) { setNameDraft(asset.name); return }
    setRenaming(true)
    try {
      await productionSync.flush()
      await api.renameAsset(project, asset.type, asset.name, newName)
      await productionSync.reload()
      toast.success(tr(`${asset.name} renommé en ${newName}`, `${asset.name} renamed to ${newName}`))
    } catch (e) {
      setNameDraft(asset.name)
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setRenaming(false)
    }
  }

  const duplicate = () => {
    const id = nid('asset')
    setState(prev => ({
      ...prev,
      assets: [...prev.assets, {
        ...asset, id, name: `${asset.name}Copy`,
        order: prev.assets.length, origin: 'user',
        steps: asset.steps.map(x => ({ ...x, id: nid('t') })),
      }],
    }))
    setSelection({ kind: 'asset', id })
  }

  const archiveDel = useArchiveDelete(project)
  const remove = () => {
    archiveDel.request(
      { kind: 'asset', type: asset.type, name: asset.name },
      `${asset.type} · ${asset.name}`,
      () => {
        setState(prev => ({ ...prev, assets: prev.assets.filter(a => a.id !== asset.id) }))
        setSelection({ kind: 'none' })
      },
    )
  }

  const addTask = () => {
    const label = formatToken(taskName)
    if (!label) return
    const subtaskUp = formatToken(subtask)

    // Merge into an existing task if this asset already has one with the same
    // name (or type_token) — avoids duplicating the whole node just to add a
    // subtask.
    const existing = asset.steps.find(x =>
      x.name === label ||
      x.step_tokens.includes(label)
    )
    if (existing) {
      setState(prev => ({
        ...prev,
        assets: prev.assets.map(a => a.id !== asset.id ? a : {
          ...a,
          steps: a.steps.map(x => x.id !== existing.id ? x : {
            ...x,
            known_tasks: subtaskUp && !x.known_tasks.includes(subtaskUp)
              ? [...x.known_tasks, subtaskUp]
              : x.known_tasks,
          }),
        }),
      }))
      setTaskName(''); setSubtask('')
      return
    }

    const id = nid('t')
    const newTask: ProductionStep = {
      id, name: label, order: asset.steps.length,
      step_tokens: [label],
      known_tasks: subtaskUp ? [subtaskUp] : [],
      origin: 'user',
    }
    setState(prev => ({
      ...prev,
      assets: prev.assets.map(a => a.id === asset.id ? { ...a, steps: [...a.steps, newTask] } : a),
    }))
    setTaskName(''); setSubtask('')
  }

  return (
    <>
      <div style={_pad}>
        <div style={_lbl}>{asset.type} · {asset.name}</div>
        <input
          value={nameDraft}
          disabled={renaming}
          onChange={e => setNameDraft(e.target.value)}
          onBlur={() => void rename()}
          onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}
          style={{ ..._input, width: '100%' }}
        />
        <div style={{ display: 'flex', gap: 6, marginTop: 8 }}>
          <ProdBtn variant="ghost" size="sm" onClick={duplicate}>
            <Copy size={10} strokeWidth={1.75} /> {t('prod.duplicate')}
          </ProdBtn>
          <ProdBtn variant="danger" size="sm" onClick={remove}>
            <Trash2 size={10} strokeWidth={1.75} /> {t('prod.delete')}
          </ProdBtn>
        </div>
      </div>

      <div style={_pad}>
        <div style={_lbl}>{t('prod.newTask')}</div>
        <input
          value={taskName}
          onChange={e => setTaskName(e.target.value)}
          list="prod-task-tokens"
          style={{ ..._input, width: '100%' }}
        />
        <datalist id="prod-task-tokens">
          {projectTaskTokens.map(x => <option key={x} value={x} />)}
        </datalist>

        <div style={{ ..._lbl, marginTop: 8 }}>SUBTASK</div>
        <input
          value={subtask}
          onChange={e => setSubtask(e.target.value)}
          list="prod-subtask-suggest"
          onKeyDown={e => { if (e.key === 'Enter') addTask() }}
          style={{ ..._input, width: '100%' }}
        />
        <datalist id="prod-subtask-suggest">
          {subtaskSuggestions.map(x => <option key={x} value={x} />)}
        </datalist>

        <ProdBtn full onClick={addTask} style={{ marginTop: 6 }} disabled={!taskName.trim()}>
          <Plus size={12} strokeWidth={2} /> {t('prod.newTask')}
        </ProdBtn>
      </div>
      {archiveDel.modal}
    </>
  )
}

// ── group actions ────────────────────────────────────────────────────────────
function GroupSection({ group, setState, setSelection }: {
  group:        ProductionAssetGroup
  setState:     (patch: (prev: ProductionState) => ProductionState) => void
  setSelection: (s: Selection) => void
}) {
  const { tr } = useTr()
  const { t } = useI18n()
  const rename = (v: string) => {
    const n = v
    setState(prev => ({
      ...prev,
      asset_groups: prev.asset_groups.map(g => g.id === group.id ? { ...g, name: n } : g),
    }))
  }
  const remove = () => {
    setState(prev => ({
      ...prev,
      asset_groups: prev.asset_groups.filter(g => g.id !== group.id),
      assets: prev.assets.map(a => a.group_id === group.id ? { ...a, group_id: null } : a),
    }))
    setSelection({ kind: 'none' })
  }
  return (
    <div style={_pad}>
      <div style={_lbl}>{group.type} {tr('· GROUPE', '· GROUP')}</div>
      <input value={group.name} onChange={e => rename(e.target.value)} style={{ ..._input, width: '100%' }} />
      <ProdBtn full variant="danger" onClick={remove} style={{ marginTop: 8 }}>
        <Trash2 size={11} strokeWidth={1.75} /> {t('prod.delete')}
      </ProdBtn>
    </div>
  )
}

// ── shot / seq sections ──────────────────────────────────────────────────────
// Seq 010 / shot 0010 (ADR 0097 padding), steps of 10 so 0011 or 0015 can be slotted in between.
const NUM_STEP = 10
const nextTen = (nums: number[]) => (nums.length ? Math.floor(Math.max(...nums) / NUM_STEP) + 1 : 1) * NUM_STEP
// Seq / shot names are bare numbers ("010", "0020", ADR 0097).
const parseSeqNum  = (name: string) => (/^\d+$/.test(name) ? Number(name) : NaN)
const parseShotNum = parseSeqNum

// Compute the .order value that inserts a new entity numerically-in-place
// among *sortedNumbers* (values already sorted ascending). Entity is placed
// right before the first entry with a strictly greater number; if none, at end.
function computeInsertOrder(existing: Array<{ order: number; num: number }>, newNum: number): number {
  const sorted = [...existing].sort((a, b) => a.order - b.order)
  // Find the first item whose num > newNum → new order = that order (shift later items).
  const idx = sorted.findIndex(x => x.num > newNum)
  return idx === -1 ? sorted.length : sorted[idx].order
}

// After inserting an item at position *pos*, shift every order >= pos by +1 (for the "before N+1" semantic).
function shiftOrders<T extends { id: string; order: number }>(list: T[], fromOrder: number, exceptId: string): T[] {
  return list.map(x => (x.id !== exceptId && x.order >= fromOrder ? { ...x, order: x.order + 1 } : x))
}

function ShotCreateSection({ state, setState, setSelection }: {
  state:        ProductionState
  setState:     (patch: (prev: ProductionState) => ProductionState) => void
  setSelection: (s: Selection) => void
}) {
  const { tr } = useTr()
  const { t } = useI18n()
  const [num, setNum] = useState('')
  const [sub, setSub] = useState('')
  const [label, setLabel] = useState('')
  const create = () => {
    // No main number -> next ten after the last sequence (0010, 0020...), plus the secondary digit.
    const n = num ? composeNum(num, sub)
      : nextTen(state.sequences.map(s => parseSeqNum(s.name)).filter(x => !Number.isNaN(x))) + composeNum('', sub)
    if (n <= 0) return
    const nm = formatNumber(n, SEQ_PADDING)
    if (state.sequences.some(s => s.name === nm)) return
    const id = nid('seq')
    const pos = computeInsertOrder(
      state.sequences.map(s => ({ order: s.order, num: parseSeqNum(s.name) })).filter(x => !Number.isNaN(x.num)),
      n,
    )
    setState(prev => ({
      ...prev,
      sequences: [
        ...shiftOrders(prev.sequences, pos, ''),
        { id, name: nm, label: label.trim() || undefined,
          order: pos, steps: [], assets: [], notes: '', origin: 'user' },
      ],
    }))
    setSelection({ kind: 'seq', id })
    setNum(''); setSub(''); setLabel('')
  }
  return (
    <div style={_pad}>
      <div style={_lbl}>{t('prod.newSequence')}</div>
      <div style={{ display: 'flex', gap: 6 }}>
        <SplitNumInputs main={num} sub={sub} setMain={setNum} setSub={setSub} onEnter={create} />
        <input
          value={label}
          placeholder={tr('Label (optionnel)', 'Label (optional)')}
          onChange={e => setLabel(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') create() }}
          style={{ ..._input, flex: 1, fontFamily: 'var(--sans)' }}
        />
      </div>
      <ProdBtn full onClick={create} style={{ marginTop: 6 }}>
        <Plus size={12} strokeWidth={2} /> {t('prod.newSequence')}
      </ProdBtn>
    </div>
  )
}

function SeqSection({ project, seq, state, setState, setSelection, shotStepTokens }: {
  project:         string
  seq:             ProductionSequence
  state:           ProductionState
  setState:        (patch: (prev: ProductionState) => ProductionState) => void
  setSelection:    (s: Selection) => void
  shotStepTokens: string[]
}) {
  const { tr } = useTr()
  const { t }         = useI18n()
  const [shotNum, setShotNum] = useState('')
  const [shotSub, setShotSub] = useState('')
  const [shotLabelInput, setShotLabelInput] = useState('')
  const [taskName, setTaskName] = useState('')
  const [taskSubtask, setTaskSubtask] = useState('')

  const seqNum = parseSeqNum(seq.name)
  const patchSeq = (p: Partial<ProductionSequence>) => {
    setState(prev => ({ ...prev, sequences: prev.sequences.map(s => s.id === seq.id ? { ...s, ...p, origin: 'user' } : s) }))
  }
  const [renaming, setRenaming] = useState(false)
  const changeSeqNumber = async (n: number): Promise<boolean> => {
    const newName = formatNumber(n, SEQ_PADDING)
    if (newName === seq.name) return true
    if (state.sequences.some(s => s.id !== seq.id && s.name === newName)) {
      toast.error(tr(`${newName} existe déjà`, `${newName} already exists`)); return false
    }
    setRenaming(true)
    try {
      await productionSync.flush()            // no late save of the old name after the rename
      const r = await api.renameSeqShot(project, 'seq', seq.name, '', newName)
      await productionSync.reload()           // the server holds the new name, the folders, the tokens
      toast.success(tr(`${seq.name} renommée en ${newName}`, `${seq.name} renamed to ${newName}`))
      for (const w of r.warnings ?? []) toast.warning(w)
      return true
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
      return false
    } finally {
      setRenaming(false)
    }
  }
  // Default Houdini render scene of the sequence (ADR 0036), built offline by hython.
  const [renderBusy, setRenderBusy] = useState(false)
  const makeRenderScene = async () => {
    setRenderBusy(true)
    try {
      const r = await api.createSequenceRenderScene(project, seq.name)
      if (!r.created) toast.info(tr(`La scène de rendu existe déjà : ${r.path}`, `The render scene already exists: ${r.path}`))
      else {
        const missing = r.without_stage?.length ? tr(` · sans stage : ${r.without_stage.join(', ')}`, ` · without stage: ${r.without_stage.join(', ')}`) : ''
        toast.success(tr(`Scène de rendu créée (${r.shots?.length ?? 0} shots)${missing}`, `Render scene created (${r.shots?.length ?? 0} shots)${missing}`))
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setRenderBusy(false)
    }
  }
  const openFolder = useOpenEntityFolder(project)
  const archiveDel = useArchiveDelete(project)
  const remove = () => {
    archiveDel.request(
      { kind: 'seq', seq: seq.name },
      tr(`séquence ${seq.name}`, `sequence ${seq.name}`),
      () => {
        setState(prev => ({
          ...prev,
          sequences: prev.sequences.filter(s => s.id !== seq.id),
          shots:     prev.shots.filter(s => s.seq_id !== seq.id),
        }))
        setSelection({ kind: 'none' })
      },
    )
  }
  const createShot = () => {
    // No main number -> next ten after the last shot of the sequence (0010, 0020...), plus the secondary digit.
    const n = shotNum ? composeNum(shotNum, shotSub)
      : nextTen(state.shots
          .filter(s => s.seq_id === seq.id)
          .map(s => parseShotNum(s.name))
          .filter(x => !Number.isNaN(x))) + composeNum('', shotSub)
    if (n <= 0) return
    const nm = formatNumber(n, SHOT_PADDING)
    if (state.shots.some(s => s.seq_id === seq.id && s.name === nm)) return
    const id = nid('shot')
    const siblings = state.shots.filter(s => s.seq_id === seq.id)
    const pos = computeInsertOrder(
      siblings.map(s => ({ order: s.order, num: parseShotNum(s.name) })).filter(x => !Number.isNaN(x.num)),
      n,
    )
    const shiftedInSeq = shiftOrders(siblings, pos, '')
    const shiftedIds = new Set(shiftedInSeq.map(s => s.id))
    setState(prev => ({
      ...prev,
      shots: [
        ...prev.shots.map(s => shiftedIds.has(s.id) ? { ...s, order: s.order + 1 } : s),
        { id, seq_id: seq.id, name: nm, label: shotLabelInput.trim() || undefined,
          order: pos,
          inherit_steps: true, inherit_assets: true,
          steps: [], assets: [], step_details: {}, origin: 'user' },
      ],
    }))
    // Keep the seq focused; user is bulk-adding shots.
    setShotNum(''); setShotSub(''); setShotLabelInput('')
  }

  const addTask = () => {
    const label = formatToken(taskName)
    if (!label) return
    const subtaskUp = formatToken(taskSubtask)
    const existing = seq.steps.find(x =>
      x.name === label || x.step_tokens.includes(label))
    if (existing) {
      setState(prev => ({
        ...prev,
        sequences: prev.sequences.map(s => s.id !== seq.id ? s : {
          ...s,
          steps: s.steps.map(x => x.id !== existing.id ? x : {
            ...x,
            known_tasks: subtaskUp && !x.known_tasks.includes(subtaskUp)
              ? [...x.known_tasks, subtaskUp]
              : x.known_tasks,
          }),
        }),
      }))
      setTaskName(''); setTaskSubtask('')
      return
    }
    const known: string[] = []
    if (subtaskUp) known.push(subtaskUp)
    const newTask: ProductionStep = {
      id: nid('t'), name: label, order: seq.steps.length,
      step_tokens: [label], known_tasks: known, origin: 'user',
    }
    setState(prev => ({
      ...prev,
      sequences: prev.sequences.map(s => s.id === seq.id ? { ...s, steps: [...s.steps, newTask] } : s),
    }))
    setTaskName(''); setTaskSubtask('')
  }

  const locked = !!seq.locked
  const setLock = (lock: ProductionLock | undefined) =>
    setState(prev => ({ ...prev, sequences: prev.sequences.map(s => s.id === seq.id ? { ...s, locked: lock } : s) }))

  return (
    <>
      <div style={_pad}>
        <div style={_lbl}>{tr('SÉQUENCE ·', 'SEQUENCE ·')} {seq.name}{seq.label ? ` — ${seq.label}` : ''}</div>
        <fieldset disabled={locked} style={_lockedFieldset}>
        <div style={{ display: 'flex', gap: 6, alignItems: 'stretch' }}>
          <SplitNumberField value={seqNum} onCommit={changeSeqNumber} busy={renaming} />
          <input
            value={seq.label ?? ''}
            onChange={e => patchSeq({ label: e.target.value || undefined })}
            placeholder={tr('Label (optionnel)', 'Label (optional)')}
            style={{ ..._input, flex: 1, fontFamily: 'var(--sans)' }}
          />
          <SeqColorPicker seq={seq} onPick={c => patchSeq({ color: c })} onReset={() => patchSeq({ color: undefined })} />
        </div>
        </fieldset>
        <ProdBtn full variant="ghost" onClick={() => { void openFolder({ kind: 'seq', seq: seq.name }, seq.name) }} style={{ marginTop: 6 }}>
          <FolderOpen size={11} strokeWidth={1.75} /> {tr('Ouvrir dans le Folder Manager', 'Open in the Folder Manager')}
        </ProdBtn>
        <LockControl project={project} kind="seq" seqName={seq.name} shotName=""
                     own={seq.locked} inherited={undefined} onChange={setLock} />
        {!locked && (
          <ProdBtn full variant="danger" onClick={remove} style={{ marginTop: 6 }}>
            <Trash2 size={11} strokeWidth={1.75} /> {t('prod.delete')}
          </ProdBtn>
        )}
      </div>

      <div style={_pad}>
        <div style={_lbl}>{tr('RENDU', 'RENDER')}</div>
        <ProdBtn full onClick={() => { void makeRenderScene() }} disabled={renderBusy}>
          <Clapperboard size={12} strokeWidth={1.75} /> {renderBusy ? tr('Création en cours…', 'Creating…') : tr('Scène de rendu Houdini', 'Houdini render scene')}
        </ProdBtn>
        <div style={{ ..._lbl, marginTop: 6, textTransform: 'none', letterSpacing: 0 }}>
          {tr('Un FLUX Shot et un ROP Karma par shot, dans', 'One FLUX Shot and one Karma ROP per shot, in')} {seq.name}{tr('_render.hip. Une scène existante n\'est jamais écrasée.', '_render.hip. An existing scene is never overwritten.')}
        </div>
      </div>

      <fieldset disabled={locked} style={_lockedFieldset}>
      <AssetsPicker
        state={state}
        setState={setState}
        entityKind="seq"
        entity={seq}
        project={project}
      />
      </fieldset>

      <div style={_pad}>
        <div style={_lbl}>{t('prod.newShot')}</div>
        <div style={{ display: 'flex', gap: 6 }}>
          <SplitNumInputs main={shotNum} sub={shotSub} setMain={setShotNum} setSub={setShotSub} onEnter={createShot} />
          <input
            value={shotLabelInput}
            placeholder={tr('Label (optionnel)', 'Label (optional)')}
            onChange={e => setShotLabelInput(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') createShot() }}
            style={{ ..._input, flex: 1, fontFamily: 'var(--sans)' }}
          />
        </div>
        <ProdBtn full onClick={createShot} style={{ marginTop: 6 }}>
          <Plus size={12} strokeWidth={2} /> {t('prod.newShot')}
        </ProdBtn>
      </div>

      <fieldset disabled={locked} style={_lockedFieldset}>
      <div style={_pad}>
        <div style={_lbl}>{t('prod.newTask')} {tr('(séquence)', '(sequence)')}</div>
        <input
          value={taskName}
          onChange={e => setTaskName(e.target.value)}
          list="prod-shot-task-tokens"
          style={{ ..._input, width: '100%' }}
        />
        <datalist id="prod-shot-task-tokens">
          {shotStepTokens.map(x => <option key={x} value={x} />)}
        </datalist>
        <div style={{ ..._lbl, marginTop: 6 }}>{tr('SUBTASK (optionnel)', 'SUBTASK (optional)')}</div>
        <input
          value={taskSubtask}
          onChange={e => setTaskSubtask(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') addTask() }}
          style={{ ..._input, width: '100%' }}
        />
        <ProdBtn full onClick={addTask} style={{ marginTop: 6 }} disabled={!taskName.trim()}>
          <Plus size={12} strokeWidth={2} /> {t('prod.newTask')}
        </ProdBtn>
      </div>
      </fieldset>
      {archiveDel.modal}
    </>
  )
}

function ShotSection({ project, shot, state, setState, setSelection, shotStepTokens }: {
  project:         string
  shot:            ProductionShot
  state:           ProductionState
  setState:        (patch: (prev: ProductionState) => ProductionState) => void
  setSelection:    (s: Selection) => void
  shotStepTokens: string[]
}) {
  const { tr } = useTr()
  const { t } = useI18n()
  const seq = state.sequences.find(s => s.id === shot.seq_id) ?? null
  const [taskName, setTaskName]     = useState('')
  const [taskSubtask, setTaskSubtask] = useState('')

  const shotNum = parseShotNum(shot.name)
  const patchShot = (p: Partial<ProductionShot>) => {
    setState(prev => ({ ...prev, shots: prev.shots.map(s => s.id === shot.id ? { ...s, ...p, origin: 'user' } : s) }))
  }
  const [renaming, setRenaming] = useState(false)
  const changeShotNumber = async (n: number): Promise<boolean> => {
    const newName = formatNumber(n, SHOT_PADDING)
    if (newName === shot.name) return true
    if (!seq) return false
    if (state.shots.some(s => s.id !== shot.id && s.seq_id === shot.seq_id && s.name === newName)) {
      toast.error(tr(`${newName} existe déjà dans ${seq.name}`, `${newName} already exists in ${seq.name}`)); return false
    }
    setRenaming(true)
    try {
      await productionSync.flush()
      const r = await api.renameSeqShot(project, 'shot', seq.name, shot.name, newName)
      await productionSync.reload()
      toast.success(tr(`${shot.name} renommé en ${newName}`, `${shot.name} renamed to ${newName}`))
      for (const w of r.warnings ?? []) toast.warning(w)
      return true
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
      return false
    } finally {
      setRenaming(false)
    }
  }
  const openFolder = useOpenEntityFolder(project)
  const archiveDel = useArchiveDelete(project)
  const remove = () => {
    archiveDel.request(
      { kind: 'shot', seq: seq?.name ?? '', shot: shot.name },
      `shot ${seq?.name ?? '?'} · ${shot.name}`,
      () => {
        setState(prev => ({ ...prev, shots: prev.shots.filter(s => s.id !== shot.id) }))
        setSelection({ kind: 'none' })
      },
    )
  }
  const addTask = () => {
    const label = formatToken(taskName)
    if (!label) return
    const subtaskUp = formatToken(taskSubtask)
    const existing = shot.steps.find(x =>
      x.name === label || x.step_tokens.includes(label))
    if (existing) {
      setState(prev => ({
        ...prev,
        shots: prev.shots.map(s => s.id !== shot.id ? s : {
          ...s,
          steps: s.steps.map(x => x.id !== existing.id ? x : {
            ...x,
            known_tasks: subtaskUp && !x.known_tasks.includes(subtaskUp)
              ? [...x.known_tasks, subtaskUp]
              : x.known_tasks,
          }),
        }),
      }))
      setTaskName(''); setTaskSubtask('')
      return
    }
    const known: string[] = []
    if (subtaskUp) known.push(subtaskUp)
    const newTask: ProductionStep = {
      id: nid('t'), name: label, order: shot.steps.length,
      step_tokens: [label], known_tasks: known, origin: 'user',
    }
    setState(prev => ({
      ...prev,
      shots: prev.shots.map(s => s.id === shot.id ? { ...s, steps: [...s.steps, newTask] } : s),
    }))
    setTaskName(''); setTaskSubtask('')
  }

  const locked = !!shot.locked || !!seq?.locked
  const setLock = (lock: ProductionLock | undefined) =>
    setState(prev => ({ ...prev, shots: prev.shots.map(s => s.id === shot.id ? { ...s, locked: lock } : s) }))

  return (
    <>
      <div style={_pad}>
        <div style={_lbl}>SHOT · {seq?.name ?? '?'} · {shot.name}{shot.label ? ` — ${shot.label}` : ''}</div>
        <fieldset disabled={locked} style={_lockedFieldset}>
        <div style={{ display: 'flex', gap: 6 }}>
          <SplitNumberField value={shotNum} onCommit={changeShotNumber} busy={renaming} />
          <input
            value={shot.label ?? ''}
            onChange={e => patchShot({ label: e.target.value || undefined })}
            placeholder={tr('Label (optionnel)', 'Label (optional)')}
            style={{ ..._input, flex: 1, fontFamily: 'var(--sans)' }}
          />
        </div>
        <div style={{ ..._lbl, marginTop: 8 }}>{tr('Plage d\'images (stage USD)', 'Frame range (USD stage)')}</div>
        <div style={{ display: 'flex', gap: 6 }}>
          <input
            value={shot.frame_start ?? ''}
            onChange={e => patchShot({ frame_start: parseFrame(e.target.value) })}
            placeholder={tr('Début', 'Start')} style={{ ..._input, flex: 1 }}
          />
          <input
            value={shot.frame_end ?? ''}
            onChange={e => patchShot({ frame_end: parseFrame(e.target.value) })}
            placeholder={tr('Fin', 'End')} style={{ ..._input, flex: 1 }}
          />
        </div>
        </fieldset>
        <ProdBtn full variant="ghost" disabled={!seq} style={{ marginTop: 6 }}
                 onClick={() => { if (seq) void openFolder({ kind: 'shot', seq: seq.name, shot: shot.name }, `${seq.name} · ${shot.name}`) }}>
          <FolderOpen size={11} strokeWidth={1.75} /> {tr('Ouvrir dans le Folder Manager', 'Open in the Folder Manager')}
        </ProdBtn>
        {seq && (
          <LockControl project={project} kind="shot" seqName={seq.name} shotName={shot.name}
                       own={shot.locked} inherited={seq.locked} onChange={setLock} />
        )}
        {!locked && (
          <ProdBtn full variant="danger" onClick={remove} style={{ marginTop: 6 }}>
            <Trash2 size={11} strokeWidth={1.75} /> {t('prod.delete')}
          </ProdBtn>
        )}
      </div>

      <fieldset disabled={locked} style={_lockedFieldset}>
      <div style={_pad}>
        <label style={{ ..._lbl, display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer', marginBottom: 6 }}>
          <input type="checkbox" checked={shot.inherit_steps}
                 onChange={e => patchShot({ inherit_steps: e.target.checked })}
                 style={{ accentColor: 'var(--accent)' }} />
          <span>{t('prod.inheritTasks')}</span>
        </label>
        <label style={{ ..._lbl, display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
          <input type="checkbox" checked={shot.inherit_assets}
                 onChange={e => patchShot({ inherit_assets: e.target.checked })}
                 style={{ accentColor: 'var(--accent)' }} />
          <span>{t('prod.inheritAssets')}</span>
        </label>
      </div>

      <AssetsPicker state={state} setState={setState} entityKind="shot" entity={shot} project={project}
                    title={shot.inherit_assets ? tr('Casting du shot (en plus de la séquence)', 'Shot casting (on top of the sequence one)') : undefined} />

      {!shot.inherit_steps && (
        <div style={_pad}>
          <div style={_lbl}>{t('prod.newTask')}</div>
          <input
            value={taskName}
            onChange={e => setTaskName(e.target.value)}
            list="prod-shot-task-tokens"
            style={{ ..._input, width: '100%' }}
          />
          <datalist id="prod-shot-task-tokens">
            {shotStepTokens.map(x => <option key={x} value={x} />)}
          </datalist>
          <div style={{ ..._lbl, marginTop: 6 }}>{tr('TASK (optionnel)', 'TASK (optional)')}</div>
          <input
            value={taskSubtask}
            onChange={e => setTaskSubtask(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') addTask() }}
            style={{ ..._input, width: '100%' }}
          />
          <ProdBtn full onClick={addTask} style={{ marginTop: 6 }} disabled={!taskName.trim()}>
            <Plus size={12} strokeWidth={2} /> {t('prod.newTask')}
          </ProdBtn>
        </div>
      )}
      </fieldset>
      {archiveDel.modal}
    </>
  )
}

// ── assets picker (button + modal box) ──────────────────────────────────────
function AssetsPicker({ state, setState, entityKind, entity, title, project }: {
  project:    string
  state:      ProductionState
  setState:   (patch: (prev: ProductionState) => ProductionState) => void
  entityKind: 'seq' | 'shot'
  entity:     ProductionSequence | ProductionShot
  title?:     string
}) {
  const { tr } = useTr()
  const { t } = useI18n()
  const profile = useProfile(project)
  const [modalOpen, setModalOpen] = useState(false)
  const linked = entity.assets ?? []

  const editLinks = (fn: (arr: CastingLink[]) => CastingLink[]) => {
    setState(prev => {
      if (entityKind === 'seq') {
        return { ...prev, sequences: prev.sequences.map(s => s.id === entity.id ? { ...s, assets: fn(s.assets ?? []) } : s) }
      }
      return { ...prev, shots: prev.shots.map(s => s.id === entity.id ? { ...s, assets: fn(s.assets ?? []) } : s) }
    })
  }
  const removeChip = (id: string) => editLinks(arr => arr.filter(x => x.id !== id))
  // Number of instances in the shot stage (ADR 0020): DINGO_01, DINGO_02...
  const setCount = (id: string, delta: number) => editLinks(arr => arr.map(x => x.id === id
    ? { ...x, count: Math.max(1, (x.count ?? 1) + delta) } : x))
  // Pinned USD version (ADR 0048): "" = follows LAST, the key is dropped.
  const setVersion = (id: string, version: string) => editLinks(arr => arr.map(x => {
    if (x.id !== id) return x
    const { version: _old, ...rest } = x
    return version ? { ...rest, version } : rest
  }))

  return (
    <div style={_pad}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
        <div style={_lbl}>{title ?? t('prod.tabAssets')}</div>
        <span style={{ fontSize: 10.5, color: 'var(--ink-4)' }}>· {linked.length}</span>
        <span style={{ flex: 1 }} />
        <ProdBtn size="sm" variant="ghost" onClick={() => setModalOpen(true)}>
          <Plus size={10} strokeWidth={2} /> {tr('Ajouter', 'Add')}
        </ProdBtn>
      </div>

      {linked.length === 0 && (
        <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>—</div>
      )}
      {linked.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
          {linked.map(l => {
            const a = state.assets.find(x => x.id === l.id)
            const color = a ? profile.color('type', a.type) : 'var(--ink-4)'
            return (
              <span key={l.id}
                    title={l.origin === 'auto' ? tr(`${l.ref} (ajoute par une anim publiée)`, `${l.ref} (added by a published anim)`) : l.ref}
                    style={{
                      display: 'inline-flex', alignItems: 'center', gap: 4,
                      padding: '3px 9px', borderRadius: 999,
                      background: color, color: 'var(--paper)',
                      fontFamily: 'var(--sans)', fontSize: 11, fontWeight: 600,
                    }}>
                {a?.name ?? l.ref}
                {(l.count ?? 1) > 1 && <span style={{ opacity: 0.85 }}>x{l.count}</span>}
                <span title={tr('Une instance de moins', 'One instance less')} onClick={() => setCount(l.id, -1)}
                      style={{ cursor: 'pointer', opacity: 0.75, padding: '0 2px' }}>-</span>
                <span title={tr('Une instance de plus', 'One instance more')} onClick={() => setCount(l.id, 1)}
                      style={{ cursor: 'pointer', opacity: 0.75, padding: '0 2px' }}>+</span>
                {a && <VersionPin project={project} name={a.name} value={l.version ?? ''}
                                  onChange={v => setVersion(l.id, v)} />}
                <span title={tr('Retirer', 'Remove')} onClick={() => removeChip(l.id)}
                      style={{ cursor: 'pointer', opacity: 0.75 }}>×</span>
              </span>
            )
          })}
        </div>
      )}

      {modalOpen && (
        <AssetsPickerModal
          state={state}
          setState={setState}
          entityKind={entityKind}
          entity={entity}
          onClose={() => setModalOpen(false)}
        />
      )}
    </div>
  )
}

// Published USD versions of an asset, cached for the session (one GET per asset).
const _versionsCache = new Map<string, Promise<string[]>>()
export function assetUsdVersions(project: string, name: string): Promise<string[]> {
  const key = `${project}/${name}`
  let hit = _versionsCache.get(key)
  if (!hit) {
    hit = api.getUsdAsset(project, name)
      .then(info => info.component?.versions ?? info.assembly?.versions ?? [])
      .catch(() => [])
    _versionsCache.set(key, hit)
  }
  return hit
}

// Version selector of a casting link (ADR 0048): LAST or one published vNNN.
function VersionPin({ project, name, value, onChange }: {
  project: string; name: string; value: string; onChange: (v: string) => void
}) {
  const { t } = useI18n()
  const [versions, setVersions] = useState<string[] | null>(null)
  const load = () => {
    if (versions === null) {
      _versionsCache.delete(`${project}/${name}`)     // fresh list when the menu opens
      assetUsdVersions(project, name).then(setVersions)
    }
  }
  const options = [...new Set([...(versions ?? []), ...(value ? [value] : [])])].reverse()
  return (
    <select value={value} onMouseDown={load} onFocus={load}
            onChange={e => onChange(e.target.value)}
            title={value ? t('prod.versionPinned').replace('{v}', value) : t('prod.versionLast')}
            onClick={e => e.stopPropagation()}
            style={{
              fontSize: 10.5, fontWeight: 600, fontFamily: 'var(--sans)', cursor: 'pointer',
              border: 'none', borderRadius: 999, padding: '0 4px',
              background: value ? 'var(--paper)' : 'transparent',
              color: value ? 'var(--ink)' : 'var(--paper)',
            }}>
      <option value="">LAST</option>
      {options.map(v => <option key={v} value={v}>{t('prod.versionPinned').replace('{v}', v)}</option>)}
    </select>
  )
}

function AssetsPickerModal({ state, setState, entityKind, entity, onClose }: {
  state:      ProductionState
  setState:   (patch: (prev: ProductionState) => ProductionState) => void
  entityKind: 'seq' | 'shot'
  entity:     ProductionSequence | ProductionShot
  onClose:    () => void
}) {
  const { tr } = useTr()
  const { t } = useI18n()
  const profile = useProfile(useProject().project)
  const [query, setQuery] = useState('')

  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [onClose])

  const linkedIds = new Set((entity.assets ?? []).map(l => l.id))
  const toggle = (a: Asset) => {
    const ref = `${a.type}/${a.name}`
    setState(prev => {
      const patchAssets = (existing: CastingLink[]) => {
        if (existing.some(x => x.id === a.id)) return existing.filter(x => x.id !== a.id)
        return [...existing, { id: a.id, ref }]
      }
      if (entityKind === 'seq') {
        return { ...prev, sequences: prev.sequences.map(s => s.id === entity.id ? { ...s, assets: patchAssets(s.assets ?? []) } : s) }
      }
      return { ...prev, shots: prev.shots.map(s => s.id === entity.id ? { ...s, assets: patchAssets(s.assets ?? []) } : s) }
    })
  }

  const byCategory = useMemo(() => {
    const q = query.trim().toUpperCase()
    const m = new Map<string, Asset[]>()
    for (const cls of TYPE_ORDER) m.set(cls, [])
    for (const a of state.assets) {
      if (q && !a.name.toUpperCase().includes(q) && !a.type.toUpperCase().includes(q)) continue
      const c = assetDisplayType(a.type)
      const list = m.get(c) ?? []
      list.push(a); m.set(c, list)
    }
    for (const arr of m.values()) arr.sort((a, b) => a.name.localeCompare(b.name))
    return m
  }, [state.assets, query])

  const title = entityKind === 'seq'
    ? `Assets — ${(entity as ProductionSequence).name}`
    : `Assets — ${(entity as ProductionShot).name}`

  return (
    <div style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.55)', zIndex: 2000,
      display: 'flex', alignItems: 'center', justifyContent: 'center',
    }} onClick={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div style={{
        background: 'var(--paper)', border: '1px solid var(--rule-2)', borderRadius: 12,
        boxShadow: 'var(--shadow)', width: 640, maxWidth: '92vw',
        maxHeight: '80vh', display: 'flex', flexDirection: 'column',
      }}>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 10,
          padding: '14px 18px', borderBottom: '1px solid var(--rule)',
        }}>
          <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--ink)' }}>{title}</div>
          <span style={{ fontSize: 11, color: 'var(--ink-4)' }}>
            {t('prod.tabAssets')} · {linkedIds.size} {tr('lié', 'linked')}{linkedIds.size > 1 ? 's' : ''}
          </span>
          <span style={{ flex: 1 }} />
          <button onClick={onClose} title={tr('Fermer', 'Close')} style={{
            width: 26, height: 22, borderRadius: 4, border: '1px solid var(--rule-2)',
            background: 'var(--paper-2)', color: 'var(--ink-2)', cursor: 'pointer',
            display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
          }}><X size={12} strokeWidth={1.75} /></button>
        </div>

        <div style={{ padding: '10px 18px', borderBottom: '1px solid var(--rule)' }}>
          <input
            autoFocus
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder={tr('Rechercher un asset…', 'Search an asset…')}
            style={{
              width: '100%', height: 32,
              background: 'var(--paper-2)', color: 'var(--ink)',
              border: '1px solid var(--rule-2)', borderRadius: 6,
              padding: '0 10px', outline: 'none',
              fontFamily: 'var(--sans)', fontSize: 11,
            }}
          />
        </div>

        <div style={{ flex: 1, overflowY: 'auto', padding: '12px 18px' }}>
          {state.assets.length === 0 && (
            <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('Aucun asset dans ce projet.', 'No asset in this project.')}</div>
          )}
          {TYPE_ORDER.map(cls => {
            const arr = byCategory.get(cls) ?? []
            if (arr.length === 0) return null
            const color = profile.color('type', cls)
            return (
              <div key={cls} style={{ marginBottom: 16 }}>
                <div style={{
                  display: 'inline-flex', alignItems: 'center', gap: 6, marginBottom: 8,
                  padding: '4px 10px', borderRadius: 5,
                  background: color, color: 'var(--paper)',
                  fontFamily: 'var(--sans)', fontSize: 11, fontWeight: 600, letterSpacing: '0.04em',
                }}>
                  <span style={{ width: 5, height: 5, borderRadius: '50%', background: 'var(--paper)' }} />
                  {profile.plural('type', cls)}
                  <span style={{ opacity: 0.75 }}>· {arr.length}</span>
                </div>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {arr.map(a => {
                    const on = linkedIds.has(a.id)
                    return (
                      <button key={a.id} onClick={() => toggle(a)} title={`${a.type}/${a.name}`}
                              style={{
                                display: 'inline-flex', alignItems: 'center', gap: 5,
                                padding: '6px 12px', borderRadius: 8,
                                background: on ? color : 'var(--paper-2)',
                                color: on ? 'var(--paper)' : 'var(--ink-2)',
                                border: `1px solid ${on ? color : 'var(--rule-2)'}`,
                                fontFamily: 'var(--sans)', fontSize: 11, fontWeight: on ? 600 : 500,
                                cursor: 'pointer',
                                boxShadow: on ? '0 2px 4px rgba(0,0,0,0.25)' : 'none',
                              }}>
                        {on && <Check size={11} strokeWidth={2.5} />}
                        {a.name}
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          })}
        </div>

        <div style={{
          display: 'flex', justifyContent: 'flex-end', gap: 8,
          padding: '12px 18px', borderTop: '1px solid var(--rule)',
        }}>
          <ProdBtn variant="ghost" onClick={onClose}>{tr('Fermer', 'Close')}</ProdBtn>
        </div>
      </div>
    </div>
  )
}

// ── seq color picker ────────────────────────────────────────────────────────
function SeqColorPicker({ seq, onPick, onReset }: {
  seq:     ProductionSequence
  onPick:  (hex: string) => void
  onReset: () => void
}) {
  const { tr } = useTr()
  const effective = seq.color || defaultSeqColor(seq.id || seq.name)
  const shotShade = shotColorFromSeqColor(effective)
  const isCustom = !!seq.color
  return (
    <label
      title={tr(`Couleur de la séquence · shot: dérivé\nClic-droit : réinitialiser`, 'Sequence color · shot: derived Right-click: reset')}
      onContextMenu={e => { e.preventDefault(); if (isCustom) onReset() }}
      style={{
        position: 'relative', width: 30, minHeight: 32,
        borderRadius: 6, cursor: 'pointer',
        border: '1px solid var(--rule-2)',
        overflow: 'hidden', flexShrink: 0,
        display: 'flex', flexDirection: 'column',
      }}
    >
      <div style={{ flex: 3, background: effective }} />
      <div style={{ flex: 1, background: shotShade, borderTop: '1px solid rgba(0,0,0,0.15)' }} />
      <input
        type="color"
        value={effective}
        onChange={e => onPick(e.target.value)}
        style={{ position: 'absolute', inset: 0, opacity: 0, cursor: 'pointer' }}
      />
    </label>
  )
}

// ── inline styles ────────────────────────────────────────────────────────────
const _pad: React.CSSProperties = { padding: '12px 12px 10px', borderBottom: '1px solid var(--rule)' }
// Frame number typed in a shot range field; empty or invalid = not set.
function parseFrame(raw: string): number | undefined {
  const v = raw.replace(/[^0-9-]/g, '')
  if (!v || v === '-') return undefined
  const n = parseInt(v, 10)
  return Number.isNaN(n) ? undefined : n
}

const _lbl: React.CSSProperties = {
  fontFamily: 'var(--sans)', fontSize: 11, fontWeight: 600,
  letterSpacing: '0.05em', color: 'var(--ink-3)',
  textTransform: 'uppercase', marginBottom: 5,
}
const _input: React.CSSProperties = {
  background: 'var(--paper)', color: 'var(--ink)',
  border: '1px solid var(--rule-2)', borderRadius: 6,
  padding: '6px 9px', fontSize: 11, fontFamily: 'var(--sans)',
  outline: 'none',
  // An <input> keeps an intrinsic ~150 px width: two in a row overflowed the 260 px panel.
  minWidth: 0, boxSizing: 'border-box',
}

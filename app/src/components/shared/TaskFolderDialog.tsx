// TaskFolderDialog: create a step / task folder by hand on an asset or a shot (ADR 0103), from Production and the
// Folder Manager. The backend names the folder: the path shown is the one it will create.

import { useEffect, useId, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { X } from 'lucide-react'
import { toast } from 'sonner'
import { api, tasksOfStep, type FluxTokens, type TaskFolderEntity, type WorkSoftware } from '../../api/client'
import { WORK_SOFTWARES } from '../../lib/workScenes'
import { useTr } from '../../i18n'
import '../../pages/Production/tracking.css'

export function TaskFolderDialog({ project, entity, initialStep = '', onClose, onCreated }: {
  project:      string
  entity:       TaskFolderEntity
  initialStep?: string
  onClose:      () => void
  onCreated?:   (relPath: string) => void
}) {
  const { tr } = useTr()
  const listId = useId()
  const isShot = !!entity.shot
  const [tokens, setTokens] = useState<FluxTokens | null>(null)
  const [step, setStep] = useState(initialStep)
  const [task, setTask] = useState('')
  const [variant, setVariant] = useState('')
  const [software, setSoftware] = useState<WorkSoftware | ''>('')
  const [shown, setShown] = useState<{ path: string; exists: boolean } | null>(null)
  const [refused, setRefused] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.getTokens(project).then(answer => setTokens(answer.tokens)).catch(() => setTokens(null))
  }, [project])

  const steps = (isShot ? tokens?.step_shot : tokens?.step) ?? []
  const tasks = tasksOfStep(tokens, step.trim(), isShot)
  const complete = !!step.trim() && (!!software || !!task.trim())
  const request = JSON.stringify({ project, ...entity, step, task, variant, software })

  useEffect(() => {
    setShown(null)
    setRefused('')
    if (!complete) return
    let current = true
    const timer = setTimeout(() => {
      api.taskFolder({ ...JSON.parse(request), preview: true })
        .then(folder => { if (current) setShown({ path: folder.rel_path, exists: folder.exists }) })
        .catch(e => { if (current) setRefused(e instanceof Error ? e.message : String(e)) })
    }, 250)
    return () => { current = false; clearTimeout(timer) }
  }, [request, complete])

  const create = async () => {
    if (!shown || shown.exists || busy) return
    setBusy(true)
    try {
      const folder = await api.taskFolder({ ...JSON.parse(request), preview: false })
      toast.success(tr(`Dossier créé : ${folder.rel_path}`, `Folder created: ${folder.rel_path}`))
      onCreated?.(folder.rel_path)
      onClose()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setBusy(false)
    }
  }

  const title = isShot ? `${entity.seq} / ${entity.shot}` : entity.name
  return (
    <Dialog.Root open onOpenChange={open => { if (!open && !busy) onClose() }}>
      <Dialog.Portal>
        <Dialog.Overlay className="production-dialog-overlay" />
        <Dialog.Content className="production-dialog" onKeyDown={e => { if (e.key === 'Enter' && e.target instanceof HTMLInputElement) void create() }}>
          <div className="production-dialog-heading">
            <Dialog.Title>{tr('Nouveau dossier', 'New folder')} · {title}</Dialog.Title>
            <Dialog.Close disabled={busy} aria-label={tr('Fermer', 'Close')}><X size={16} /></Dialog.Close>
          </div>
          <Dialog.Description>{tr('Choisis dans la liste ou écris un nom libre.', 'Pick from the list or type a free name.')}</Dialog.Description>

          <label style={_field}>
            <span>{tr('Étape', 'Step')}</span>
            <input autoFocus list={`${listId}-steps`} value={step} disabled={busy} onChange={e => setStep(e.target.value)} />
            <datalist id={`${listId}-steps`}>{steps.map(name => <option key={name} value={name} />)}</datalist>
          </label>
          <label style={_field}>
            <span>{tr('Tâche', 'Task')}</span>
            <input list={`${listId}-tasks`} value={software ? '' : task} disabled={busy || !!software} onChange={e => setTask(e.target.value)} />
            <datalist id={`${listId}-tasks`}>{tasks.map(name => <option key={name} value={name} />)}</datalist>
          </label>

          <details style={{ marginTop: 10, fontSize: 12 }}>
            <summary style={{ cursor: 'pointer', color: 'var(--ink-3)' }}>{tr('Avancé', 'Advanced')}</summary>
            <label style={_field}>
              <span>{tr('Variante', 'Variant')}</span>
              <input value={software ? '' : variant} disabled={busy || !!software} onChange={e => setVariant(e.target.value)}
                placeholder={tr('Facultatif, « main » au publish', 'Optional, "main" on publish')} />
            </label>
            <label style={_field}>
              <span>{tr('Dossier de travail', 'Work folder')}</span>
              <select value={software} disabled={busy} onChange={e => setSoftware(e.target.value as WorkSoftware | '')}>
                <option value="">{tr('Non', 'No')}</option>
                {WORK_SOFTWARES.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
          </details>

          <div aria-live="polite" style={{ marginTop: 12, minHeight: 32, fontSize: 11, lineHeight: 1.45, overflowWrap: 'anywhere', color: refused ? 'var(--warn)' : 'var(--ink-3)' }}>
            {refused || (shown && (
              <>
                <code>{shown.path}</code>
                {shown.exists && <div>{tr('Ce dossier existe déjà.', 'This folder already exists.')}</div>}
              </>
            ))}
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 8 }}>
            <button className="btn primary" disabled={busy || !shown || shown.exists} onClick={() => void create()}>{tr('Créer', 'Create')}</button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

const _field: React.CSSProperties = {
  display: 'grid', gridTemplateColumns: '120px 1fr', alignItems: 'center', gap: 8, marginTop: 10, fontSize: 12,
}

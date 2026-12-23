// WorkFiles: the saved Maya and Houdini scenes of a task (ADR 0103). A version is imported into the open scene,
// never opened; the open scene is saved as the next version by the software itself, on the artist's click.

import { useEffect, useState } from 'react'
import { Save } from 'lucide-react'
import { toast } from 'sonner'
import { api, type WorkQuestion, type WorkSoftware, type WorkTask, type WorkVersion } from '../../api/client'
import { OpenInMenu, projectRelPath } from '../../components/shared/OpenInMenu'
import { readActiveInstancePort } from '../../hooks/useActiveInstances'
import { useDccStatus } from '../../hooks/useDccStatus'
import { useTr } from '../../i18n'

const SOFTWARES: { key: WorkSoftware; label: string }[] = [
  { key: 'maya', label: 'Maya' },
  { key: 'houdini', label: 'Houdini' },
]

/** The work a task panel shows: an asset (type, name), a shot (seq, shot) or a sequence (seq). */
export function workTask(project: string, task: string, kind: 'asset' | 'shot' | 'seq', type: string, name: string): WorkTask {
  if (kind === 'asset') return { project, task, type, name }
  if (kind === 'shot') return { project, task, seq: type, shot: name }
  return { project, task, seq: name }
}

export function WorkFiles({ work }: { work: WorkTask }) {
  const { tr } = useTr()
  const dcc = useDccStatus()
  const [versions, setVersions] = useState<WorkVersion[] | null>(null)
  const [error, setError] = useState('')
  const [comment, setComment] = useState('')
  const [saving, setSaving] = useState(false)
  const [reload, setReload] = useState(0)
  const workKey = JSON.stringify(work)

  useEffect(() => {
    let current = true
    api.getWorkVersions(JSON.parse(workKey) as WorkTask)
      .then(answer => { if (current) { setVersions(answer.versions); setError('') } })
      .catch(e => { if (current) setError(errorText(e)) })
    return () => { current = false }
  }, [workKey, reload])

  const questionText = (question: WorkQuestion): string => {
    if (question.kind === 'locked') {
      return tr(`${question.author} travaille sur cette tâche. Tu prends sa place.`, `${question.author} is working on this task. You take over.`)
    }
    if (question.kind === 'newer_version') {
      return tr(`La scène ouverte est ${question.loaded}, mais ${question.latest} existe déjà. Ses changements ne seront pas repris.`,
        `The open scene is ${question.loaded}, but ${question.latest} already exists. Its changes will not be included.`)
    }
    const scene = question.scene || tr('sans nom', 'untitled')
    return tr(`La scène ouverte (${scene}) ne vient pas de cette tâche.`, `The open scene (${scene}) does not come from this task.`)
  }

  const save = async (software: WorkSoftware, label: string, confirmed = false): Promise<void> => {
    setSaving(true)
    const id = toast.loading(tr(`Sauvegarde de la scène ${label}…`, `Saving the ${label} scene…`))
    try {
      const port = software === 'maya' ? readActiveInstancePort('Maya') : null
      const answer = await api.saveWork({ ...work, software, port, comment: comment.trim(), confirmed })
      if (!answer.saved) {
        toast.dismiss(id)
        const reasons = answer.questions.map(questionText).join('\n')
        const ask = tr('Sauver quand même en nouvelle version ?', 'Save as a new version anyway?')
        if (window.confirm(`${reasons}\n\n${ask}`)) await save(software, label, true)
        return
      }
      toast.success(tr(`Scène ${label} sauvée en ${answer.version}`, `${label} scene saved as ${answer.version}`), { id })
      setComment('')
      setReload(n => n + 1)
    } catch (e) {
      toast.error(errorText(e), { id, duration: 10000 })
    } finally {
      setSaving(false)
    }
  }

  const connected = SOFTWARES.filter(software => dcc[software.label]?.connected)

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {error && <div style={_hint}>{error}</div>}
      {!error && versions?.length === 0 && <div style={_hint}>{tr('Aucune version sauvée', 'No saved version')}</div>}
      {!!versions?.length && (
        <div style={{ maxHeight: 190, overflowY: versions.length > 6 ? 'auto' : 'visible' }}>
          {versions.map(v => (
            <div key={`${v.software}-${v.version}`} title={v.comment || v.scene} style={_row}>
              <strong style={{ fontFamily: 'var(--mono)' }}>{v.version}</strong>
              <span>{v.software === 'maya' ? 'Maya' : 'Houdini'}</span>
              <span style={_details}>{[v.author, (v.date ?? '').slice(0, 10), v.comment].filter(Boolean).join(' · ')}</span>
              <OpenInMenu compact project={work.project} relPath={projectRelPath(work.project, v.scene)} label={tr('Importer', 'Import')} />
            </div>
          ))}
        </div>
      )}

      {connected.length === 0
        ? <div style={_hint}>{tr('Ouvre Maya ou Houdini depuis FLUX pour sauver une version', 'Open Maya or Houdini from FLUX to save a version')}</div>
        : (
          <>
            <input value={comment} onChange={e => setComment(e.target.value)} style={_comment}
              placeholder={tr('Commentaire de la version (facultatif)', 'Version comment (optional)')}
              aria-label={tr('Commentaire de la version', 'Version comment')} />
            <div className="task-panel-actions">
              {connected.map(({ key, label }) => (
                <button key={key} className="task-panel-btn" disabled={saving} onClick={() => void save(key, label)}>
                  <Save size={11} strokeWidth={1.75} />{tr(`Sauver la scène ${label}`, `Save the ${label} scene`)}
                </button>
              ))}
            </div>
          </>
        )}
    </div>
  )
}

const errorText = (e: unknown): string => (e instanceof Error ? e.message : String(e))

const _hint: React.CSSProperties = { fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.45 }
const _row: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 8, padding: '3px 0', fontSize: 11, color: 'var(--ink-2)' }
const _details: React.CSSProperties = {
  flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--ink-4)',
}
const _comment: React.CSSProperties = {
  height: 26, padding: '0 8px', borderRadius: 6, border: '1px solid var(--rule-2)', background: 'var(--paper)',
  color: 'var(--ink)', fontFamily: 'var(--sans)', fontSize: 11,
}

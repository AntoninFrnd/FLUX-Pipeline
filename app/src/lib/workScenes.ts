// workScenes.ts - work scenes (wNNN) from the page side: their softwares, the questions asked before a save, the save.

import { toast } from 'sonner'
import { api, type WorkQuestion, type WorkSoftware, type WorkTask } from '../api/client'
import { readActiveInstancePort } from '../hooks/useActiveInstances'
import { DCC_STATUS_KEYS, SOFTWARE } from './dccs'

type Tr = (fr: string, en: string) => string

const LABELS: Record<WorkSoftware, string> = {
  maya: 'Maya', houdini: 'Houdini', blender: 'Blender', zbrush: 'ZBrush', substance_painter: 'Painter',
  substance_designer: 'Designer', mari: 'Mari', marvelous: 'Marvelous', nuke: 'Nuke', photoshop: 'Photoshop',
}

export const WORK_SOFTWARES = (Object.keys(LABELS) as WorkSoftware[]).map(key => ({ key, label: LABELS[key] }))

export const workSoftwareLabel = (software: WorkSoftware): string => LABELS[software]

/** The software of a launcher name ('Painter'), undefined when FLUX cannot save its scene. */
export function workSoftwareNamed(name: string): WorkSoftware | undefined {
  const key = SOFTWARE.find(software => software.name === name)?.key
  return WORK_SOFTWARES.find(software => software.key === key)?.key
}

/** The instance chosen in the launcher. */
export const workPort = (software: WorkSoftware): number | null => readActiveInstancePort(DCC_STATUS_KEYS[software])

/** The work a task panel shows: an asset (type, name), a shot (seq, shot) or a sequence (seq). */
export function workTask(project: string, task: string, kind: 'asset' | 'shot' | 'seq', type: string, name: string): WorkTask {
  if (kind === 'asset') return { project, task, type, name }
  if (kind === 'shot') return { project, task, seq: type, shot: name }
  return { project, task, seq: name }
}

export const errorText = (e: unknown): string => (e instanceof Error ? e.message : String(e))

export function workQuestionText(tr: Tr, question: WorkQuestion): string {
  if (question.kind === 'locked') {
    return tr(`${question.author} travaille sur cette tâche. Tu prends sa place.`, `${question.author} is working on this task. You take over.`)
  }
  if (question.kind === 'newer_version') {
    return tr(`La scène ouverte est ${question.loaded}, mais ${question.latest} existe déjà. Ses changements ne seront pas repris.`,
      `The open scene is ${question.loaded}, but ${question.latest} already exists. Its changes will not be included.`)
  }
  if (question.kind === 'maybe_unsaved') {
    return tr('Le logiciel ne dit pas si son projet est sauvé : ce qui ne l\'est pas sera perdu.',
      'The software does not tell whether its project is saved: unsaved work will be lost.')
  }
  const scene = question.scene || tr('sans nom', 'untitled')
  if (question.kind === 'unsaved') {
    return tr(`La scène ouverte (${scene}) a des changements non sauvés : ils seront perdus.`,
      `The open scene (${scene}) has unsaved changes: they will be lost.`)
  }
  return tr(`La scène ouverte (${scene}) ne vient pas de cette tâche.`, `The open scene (${scene}) does not come from this task.`)
}

/** The software saves its open scene as the next version of the task. False when it failed or the artist said no. */
export async function saveOpenScene(
  tr: Tr, work: WorkTask, software: WorkSoftware, comment: string, confirmed = false,
): Promise<boolean> {
  const label = workSoftwareLabel(software)
  const id = toast.loading(tr(`Sauvegarde de la scène ${label}…`, `Saving the ${label} scene…`))
  try {
    const answer = await api.saveWork({ ...work, software, port: workPort(software), comment: comment.trim(), confirmed })
    if (answer.saved) {
      toast.success(tr(`Scène ${label} sauvée en ${answer.version}`, `${label} scene saved as ${answer.version}`), { id })
      return true
    }
    toast.dismiss(id)
    const reasons = answer.questions.map(question => workQuestionText(tr, question)).join('\n')
    const ask = tr('Sauver quand même en nouvelle version ?', 'Save as a new version anyway?')
    return window.confirm(`${reasons}\n\n${ask}`) && await saveOpenScene(tr, work, software, comment, true)
  } catch (e) {
    toast.error(errorText(e), { id, duration: 10000 })
    return false
  }
}

/** Scene files of the artist, each copied as the next version of the task. False when one failed. */
export async function addSceneFiles(tr: Tr, work: WorkTask, paths: string[], comment: string): Promise<boolean> {
  try {
    for (const path of paths) {
      const added = await api.addWork({ ...work, path, comment: comment.trim() })
      toast.success(tr(`Scène ${workSoftwareLabel(added.software)} ajoutée en ${added.version}`,
        `${workSoftwareLabel(added.software)} scene added as ${added.version}`))
    }
    return true
  } catch (e) {
    toast.error(errorText(e), { duration: 10000 })
    return false
  }
}

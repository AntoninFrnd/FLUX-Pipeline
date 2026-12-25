// useTaskDrop.ts - files dropped from Windows on a task, a shot or an asset: a scene is the next work version of the task,
// anything else goes to the Publisher, already filled in.
import type { DragEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { useTr } from '../../i18n'
import { allowFileDrop, carriesFiles, droppedFilePaths } from '../../lib/droppedFiles'
import { softwareOfScene } from '../../lib/taskSoftware'
import { addSceneFiles, workTask } from '../../lib/workScenes'
import type { ProductionState, ProductionStep } from '../../types'
import type { TrackingEntity } from './tracking'

export interface DropTarget {
  kind: 'asset' | 'shot' | 'seq'
  type: string        // asset type, or sequence of a shot
  name: string
  taskName: string    // task of the work scenes, empty on a whole shot or asset
  step: string        // step of the publish
  subtask: string
}

/** A shot or an asset of the table, with the task under the mouse when there is one. */
export function entityDropTarget(state: ProductionState, entity: TrackingEntity, task?: ProductionStep, subtask = ''): DropTarget {
  const inTask = { name: entity.name, taskName: task?.name ?? '', step: task ? task.step_tokens[0] || task.name : '', subtask }
  if (!('seq_id' in entity)) return { kind: 'asset', type: entity.type, ...inTask }
  const sequence = state.sequences.find(seq => seq.id === entity.seq_id)
  return { kind: 'shot', type: sequence?.name ?? '', ...inTask }
}

export function useTaskDrop(project: string) {
  const { tr } = useTr()
  const navigate = useNavigate()

  /** Opens the Publisher filled in for the target. Without a subtask, it takes the default task of the step. */
  const publishHere = ({ kind, type, name, step, subtask }: DropTarget, files: string[] = []) => {
    const where = kind === 'asset' ? { type, name } : { seq: kind === 'shot' ? type : name, shot: kind === 'shot' ? name : '' }
    const sel = { ...where, step, task: subtask, variant: '' }
    navigate('/publisher', { state: { prefill: { project, mode: kind === 'asset' ? 'asset' : 'shot', sel, files } } })
  }

  const takeDrop = async (e: DragEvent, target: DropTarget, onScenesAdded?: () => void) => {
    const paths = await droppedFilePaths(e)
    if (!paths.length) { toast.info(tr('Déposer un fichier : seulement dans FLUX (Electron).', 'Dropping a file: only in the FLUX app.')); return }

    const scenes = target.taskName ? paths.filter(softwareOfScene) : []
    const others = paths.filter(path => !scenes.includes(path))
    if (scenes.length) {
      await addSceneFiles(tr, workTask(project, target.taskName, target.kind, target.type, target.name), scenes, '')
      onScenesAdded?.()
    }
    if (others.length) publishHere(target, others)
  }

  /** Drop handlers of an element. A smaller drop zone inside it goes first. */
  const dropZone = (target: DropTarget, onScenesAdded?: () => void) => ({
    onDragOver: (e: DragEvent<HTMLElement>) => {
      e.currentTarget.toggleAttribute('data-dropping', !e.defaultPrevented && allowFileDrop(e))
    },
    onDragLeave: (e: DragEvent<HTMLElement>) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) e.currentTarget.removeAttribute('data-dropping')
    },
    onDrop: (e: DragEvent<HTMLElement>) => {
      e.currentTarget.removeAttribute('data-dropping')
      if (e.defaultPrevented || !carriesFiles(e)) return
      e.preventDefault()
      void takeDrop(e, target, onScenesAdded)
    },
  })

  return { publishHere, dropZone }
}

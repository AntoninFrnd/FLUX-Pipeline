import type { ProductionAsset, ProductionDepartment, ProductionSequence, ProductionShot, ProductionState, ProductionStep, ProductionStepDetail } from '../../types'
import { STATUS_TOKENS, assigneeIncludes, assigneeList, departmentTasks, ensureTrackingTask, patchTrackingDetail } from './tracking'
import { trackingCellTasks } from './taskSelection'
import { SHOT_PADDING, formatNumber } from '../../lib/fluxNaming'
import { trNow } from '../../i18n'

export type TaskEntity = ProductionAsset | ProductionShot | ProductionSequence

/** Clear the badge, retaining task structure, assignee and all review content. Empty is explicit, even for fixed departments. */
export function clearTaskBadge(state: ProductionState, entityId: string, task: ProductionStep, subtask = ''): ProductionState {
  const key = `${task.name}${subtask ? `|${subtask}` : ''}`
  const patch = <T extends TaskEntity>(entity: T): T => {
    if (entity.id !== entityId) return entity
    const details: Record<string, ProductionStepDetail> = { ...entity.step_details, [key]: { ...entity.step_details?.[key], status: '' } }
    if (subtask && details[task.name]?.status) {
      const { status: _status, ...rest } = details[task.name]
      details[task.name] = rest
    }
    return { ...entity, step_details: details }
  }
  return { ...state, assets: state.assets.map(patch), shots: state.shots.map(patch), sequences: state.sequences.map(patch) }
}

export function patchTaskArtist(state: ProductionState, entityId: string, task: ProductionStep, subtask: string, assignee: string): ProductionState {
  const next = ensureTrackingTask(state, entityId, task)
  const key = `${task.name}${subtask ? `|${subtask}` : ''}`
  const patch = <T extends TaskEntity>(entity: T): T => entity.id === entityId
    ? { ...entity, step_details: { ...entity.step_details, [key]: { ...entity.step_details?.[key], assignee } } } : entity
  return { ...next, assets: next.assets.map(patch), shots: next.shots.map(patch), sequences: next.sequences.map(patch) }
}

export function setTaskStatus(state: ProductionState, entity: TaskEntity, task: ProductionStep, subtask: string, status: string): ProductionState {
  if ('type' in entity || 'seq_id' in entity) return patchTrackingDetail(state, entity.id, task, subtask, status)
  const key = `${task.name}${subtask ? `|${subtask}` : ''}`
  return { ...state, sequences: state.sequences.map(seq => {
    if (seq.id !== entity.id) return seq
    const details: Record<string, ProductionStepDetail> = { ...seq.step_details, [key]: { ...seq.step_details?.[key], status } }
    if (subtask && details[task.name]) {
      const { status: _status, ...rest } = details[task.name]
      details[task.name] = rest
    }
    return { ...seq, step_details: details }
  }) }
}

/** A retake comment sends the task back: status RTK, unless the project took that status out of the department. */
export function sendToRetake(state: ProductionState, entity: TaskEntity, task: ProductionStep, subtask: string, statuses: string[] = STATUS_TOKENS): ProductionState {
  return statuses.includes('RTK') ? setTaskStatus(state, entity, task, subtask, 'RTK') : state
}

export function taskPublisherPrefill(project: string, state: ProductionState, entity: TaskEntity, task: ProductionStep) {
  const token = (task.step_tokens[0] || task.name)
  if ('type' in entity) return { project, mode: 'asset', sel: { type: entity.type, name: entity.name, step: token, task: '', variant: '' } }
  return { project, mode: 'shot', sel: { seq: 'seq_id' in entity ? state.sequences.find(s => s.id === entity.seq_id)?.name ?? '' : entity.name, shot: 'seq_id' in entity ? entity.name : '', step: token, task: '', variant: '' } }
}

export function createShotBatch(state: ProductionState, seqId: string, count: number, main: string, secondary: string, label: string, id: () => string): ProductionState {
  const seq = state.sequences.find(s => s.id === seqId)
  if (!seq || seq.locked) throw new Error(trNow('Choisissez une séquence non verrouillée.', 'Choose an unlocked sequence.'))
  if (!Number.isInteger(count) || count < 1 || count > 1000) throw new Error(trNow('Le nombre de shots doit être compris entre 1 et 1000.', 'The number of shots must be between 1 and 1000.'))
  const siblings = state.shots.filter(s => s.seq_id === seqId)
  const numbers = siblings.map(s => Number(s.name)).filter(Number.isFinite)
  const start = (main ? Number(main) * 10 : (Math.floor(Math.max(0, ...numbers) / 10) + 1) * 10) + Number(secondary || 0)
  if (!Number.isInteger(start) || start <= 0 || start + (count - 1) * 10 > 9999) throw new Error(trNow('Numéro de shot invalide (0010 à 9999).', 'Invalid shot number (0010 to 9999).'))
  const names = Array.from({ length: count }, (_, i) => formatNumber(start + i * 10, SHOT_PADDING))
  if (names.some(name => siblings.some(s => s.name === name))) throw new Error(trNow('Un des shots existe déjà. Aucun shot créé.', 'One of the shots already exists. No shot created.'))
  let sorted = [...siblings].sort((a, b) => a.order - b.order)
  for (const name of names) {
    const number = Number(name)
    const before = sorted.find(s => Number(s.name) > number)
    const order = before?.order ?? Math.max(-1, ...sorted.map(s => s.order)) + 1
    sorted = sorted.map(s => s.order >= order ? { ...s, order: s.order + 1 } : s)
    const created: ProductionShot = { id: id(), seq_id: seqId, name, label: label.trim() || undefined, order, inherit_steps: true, inherit_assets: true, steps: [], assets: [], step_details: {}, origin: 'user' }
    sorted.push(created)
    sorted.sort((a, b) => a.order - b.order)
  }
  return { ...state, shots: [...state.shots.filter(s => s.seq_id !== seqId), ...sorted] }
}

/** Department-wide assignment on the task level key of every shot / asset of the department scope.
 *  'add' / 'remove' toggle one artist among several, 'clear' empties it. Subtask assignees stay independent. */
export function assignDepartment(state: ProductionState, department: ProductionDepartment, assignee: string, mode: 'add' | 'remove' | 'clear'): ProductionState {
  const entities = department.scope === 'shot' ? state.shots : state.assets
  const who = assignee.trim().toUpperCase()
  let next = state
  for (const entity of entities) {
    const tasks = mode === 'add' ? trackingCellTasks(next, entity, department, false, '') : departmentTasks(next, entity, department)
    for (const task of tasks) {
      const own = assigneeList(entity.step_details?.[task.name]?.assignee)
      const rest = mode === 'clear' ? [] : own.filter(name => name.toUpperCase() !== who)
      const value = (mode === 'add' ? [...rest, assignee.trim()] : rest).join(', ')
      if (value !== own.join(', ')) next = patchTaskArtist(next, entity.id, task, '', value)
    }
  }
  return next
}

/** True when every task of the department already lists *assignee*. */
export function departmentHasArtist(state: ProductionState, department: ProductionDepartment, assignee: string): boolean {
  const entities = department.scope === 'shot' ? state.shots : state.assets
  const tasks = entities.flatMap(entity => departmentTasks(state, entity, department).map(task => entity.step_details?.[task.name]?.assignee))
  return tasks.length > 0 && tasks.every(value => assigneeIncludes(value, assignee))
}

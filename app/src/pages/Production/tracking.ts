import type { CastingLink, ProductionAsset, ProductionDepartment, ProductionDependency, ProductionShot, ProductionState, ProductionStep, ProductionStepDetail } from '../../types'

export type TrackingEntity = ProductionAsset | ProductionShot
// Status set of a department (validation, data-status CSS hooks). Labels come from GET /profile.
export const STATUS_TOKENS = ['TODO', 'WIP', 'WFA', 'RTK', 'APPROVED']
const department = (scope: 'asset' | 'shot', id: string, name: string, tokens: string[], fixed = false): ProductionDepartment =>
  ({ id, name, step_tokens: tokens, scope, active: true, fixed, statuses: [...STATUS_TOKENS], depends_on: [] })
export const DEFAULT_DEPARTMENTS: ProductionDepartment[] = [
  department('shot', 'layout', 'Layout', ['layout', 'cam'], true),
  department('shot', 'anim', 'Animation', ['anim', 'animation'], true),
  department('shot', 'fx', 'FX', ['fx']),
  department('shot', 'lighting', 'Lighting', ['light', 'lighting'], true),
  department('shot', 'render', 'Rendering', ['render', 'rendering']),
  department('shot', 'comp', 'Compositing', ['comp']),
  department('asset', 'model', 'Modeling', ['geo', 'model', 'modeling'], true),
  department('asset', 'rig', 'Rigging', ['rig', 'rigging'], true),
  department('asset', 'look', 'Look', ['shading', 'look', 'lookdev'], true),
  department('asset', 'groom', 'Groom', ['groom']),
]
export const taskMatchesDepartment = (task: ProductionStep, dep: ProductionDepartment) => {
  const tokens = dep.step_tokens
  return tokens.includes(task.name) || task.step_tokens.some(x => tokens.includes(x))
}

/** Include inherited sequence tasks as templates, never their review details. */
export function effectiveTasks(state: ProductionState, entity: TrackingEntity): ProductionStep[] {
  if (!('seq_id' in entity) || !entity.inherit_steps) return entity.steps
  const seq = state.sequences.find(s => s.id === entity.seq_id)
  const names = new Set(entity.steps.map(t => t.name))
  return [...entity.steps, ...(seq?.steps ?? []).filter(t => !names.has(t.name))]
}

export function trackingDepartments(state: ProductionState, scope: 'asset' | 'shot'): ProductionDepartment[] {
  const configured = state.tracking?.departments ?? DEFAULT_DEPARTMENTS
  const result = configured.filter(d => d.scope === scope)
  // Once configured, this list is authoritative, including deliberate deletion.
  if (state.tracking) return result
  // Existing departments remain reachable even on projects with custom task names.
  const entities = scope === 'shot' ? state.shots : state.assets
  for (const entity of entities) for (const task of effectiveTasks(state, entity)) {
    if (!result.some(d => taskMatchesDepartment(task, d))) {
      const id = `${scope}:${task.name}`
      if (!result.some(d => d.id === id)) result.push(department(scope, id, task.name, [task.name]))
    }
  }
  return result
}

/** Fixed departments display TODO without materializing a task or disk folder. */
export function trackingTaskStatus(entity: TrackingEntity, task: ProductionStep, dep: ProductionDepartment): string {
  if (entity.step_details?.[task.name]?.status === '') return ''
  const keys = [task.name, ...task.known_tasks.map(s => `${task.name}|${s}`)]
  const reviewed = keys.some(k => Boolean(entity.step_details?.[k]?.status) || (entity.step_details?.[k]?.completion ?? 0) > 0)
  return dep.fixed || reviewed ? taskStatus(entity, task) : ''
}

/** Assignee field may hold several artists separated by commas. */
export function assigneeList(value?: string): string[] {
  return [...new Set((value ?? '').split(',').map(v => v.trim()).filter(Boolean))]
}

export function assigneeIncludes(value: string | undefined, username: string): boolean {
  const who = username.trim().toUpperCase()
  return !!who && assigneeList(value).some(v => v.toUpperCase() === who)
}

export function taskAssignedTo(entity: TrackingEntity, task: ProductionStep, username: string): boolean {
  if (!username.trim()) return false
  const name = username.trim().toUpperCase(), prefix = task.name
  return Object.entries(entity.step_details ?? {}).some(([key, detail]) =>
    (key === prefix || key.startsWith(`${prefix}|`)) && assigneeIncludes(detail.assignee, name))
}

export function moveDepartment(departments: ProductionDepartment[], from: string, to: string): ProductionDepartment[] {
  const start = departments.findIndex(d => d.id === from), end = departments.findIndex(d => d.id === to)
  if (start < 0 || end < 0 || start === end) return departments
  const next = [...departments]
  const [item] = next.splice(start, 1)
  next.splice(end, 0, item)
  return next
}

export function effectiveCasting(state: ProductionState, shot: ProductionShot): CastingLink[] {
  const own = shot.assets ?? []
  const ids = new Set(own.map(l => l.id))
  const seq = state.sequences.find(s => s.id === shot.seq_id)
  const inherited = shot.inherit_assets ? (seq?.assets ?? []) : []
  // Pinned version (ADR 0048): the shot's pin wins, a shot link without pin keeps the sequence's.
  const withPin = own.map(l => {
    if (l.version) return l
    const pin = inherited.find(s => s.id === l.id)?.version
    return pin ? { ...l, version: pin } : l
  })
  return [...withPin, ...inherited.filter(l => !ids.has(l.id))]
}

export function detailStatus(detail?: ProductionStepDetail): string {
  if (detail?.status === '') return ''
  if (detail?.status) return detail.status.toUpperCase()
  // Legacy percentages are work in progress, never evidence of review approval.
  return (detail?.completion ?? 0) > 0 ? 'WIP' : 'TODO'
}

export function departmentTasks(state: ProductionState, entity: TrackingEntity, dep: ProductionDepartment) {
  return effectiveTasks(state, entity).filter(t => taskMatchesDepartment(t, dep)).sort((a, b) => a.order - b.order)
}

export function taskStatus(entity: TrackingEntity, task: ProductionStep): string {
  const details = entity.step_details ?? {}
  if (details[task.name]?.status === '') return ''
  if (details[task.name]?.status) return detailStatus(details[task.name])
  const subs = task.known_tasks.map(s => details[`${task.name}|${s}`]).filter(Boolean)
  if (subs.length) {
    const statuses = subs.map(detailStatus)
    const unknown = statuses.find(s => !STATUS_TOKENS.includes(s))
    if (unknown) return unknown
    if (statuses.includes('RTK')) return 'RTK'
    if (subs.length === task.known_tasks.length && statuses.every(s => s === 'APPROVED')) return 'APPROVED'
    if (statuses.includes('WFA')) return 'WFA'
    if (statuses.some(s => s !== 'TODO')) return 'WIP'
  }
  return detailStatus(details[task.name])
}

export function departmentStatus(state: ProductionState, entity: TrackingEntity, dep: ProductionDepartment): string {
  const tasks = departmentTasks(state, entity, dep)
  if (!tasks.length) return 'N/A'
  const statuses = tasks.map(t => taskStatus(entity, t))
  const unknown = statuses.find(s => !STATUS_TOKENS.includes(s))
  if (unknown) return unknown
  if (statuses.includes('RTK')) return 'RTK'
  if (statuses.every(s => s === 'APPROVED')) return 'APPROVED'
  if (statuses.includes('WFA')) return 'WFA'
  if (statuses.some(s => s === 'WIP' || s === 'APPROVED')) return 'WIP'
  return 'TODO'
}

// The language read here rather than through i18n.tsx: the tests load this module on its own.
const english = () => typeof document !== 'undefined' && document.documentElement.lang === 'en'

export function dependencyLabel(state: ProductionState, dep: ProductionDependency): string {
  const entity = [...state.assets, ...state.shots].find(e => e.id === dep.entity_id)
  if (!entity) return `${english() ? 'Missing link' : 'Lien manquant'} (${dep.entity_id})`
  const seq = 'seq_id' in entity ? state.sequences.find(s => s.id === entity.seq_id) : null
  return `${seq ? `${seq.name}/` : ''}${entity.name}${dep.step ? ` · ${dep.step}` : ''}`
}

export function dependencyReady(state: ProductionState, dep: ProductionDependency): boolean {
  const entity = [...state.assets, ...state.shots].find(e => e.id === dep.entity_id)
  if (!entity) return false
  const tasks = effectiveTasks(state, entity).filter(t => !dep.step || t.name === dep.step)
  return tasks.length > 0 && tasks.every(t => taskStatus(entity, t) === 'APPROVED')
}

export function blockers(state: ProductionState, entity: TrackingEntity, dep: ProductionDepartment, departments?: ProductionDepartment[]): string[] {
  const result = (entity.dependencies ?? []).filter(d => !dependencyReady(state, d)).map(d => dependencyLabel(state, d))
  const scope = 'seq_id' in entity ? 'shot' : 'asset'
  const deps = dep.depends_on.length ? departments ?? trackingDepartments(state, scope) : []
  for (const id of dep.depends_on) {
    const prerequisite = deps.find(d => d.id === id)
    if (!prerequisite || departmentStatus(state, entity, prerequisite) !== 'APPROVED') result.push(prerequisite?.name ?? `${english() ? 'Missing department' : 'Département manquant'} (${id})`)
  }
  return result
}

/** Materialize editable templates with their own id. Locked shots accept review metadata only. */
export function ensureTrackingTask(state: ProductionState, entityId: string, template: ProductionStep): ProductionState {
  const materialize = <T extends TrackingEntity>(s: T): T => {
    if (s.id !== entityId || trackingLocked(state, s) || s.steps.some(t => t.name === template.name)) return s
    return { ...s, steps: [...s.steps, { ...template, id: `t_${crypto.randomUUID()}`, step_tokens: [...template.step_tokens], known_tasks: [...template.known_tasks] }] }
  }
  return { ...state, shots: state.shots.map(materialize), assets: state.assets.map(materialize) }
}

export function patchTrackingDetail(state: ProductionState, entityId: string, task: ProductionStep, subtask: string, status: string): ProductionState {
  const next = ensureTrackingTask(state, entityId, task)
  const key = `${task.name}${subtask ? `|${subtask}` : ''}`
  const patch = <T extends TrackingEntity>(e: T): T => {
    if (e.id !== entityId) return e
    const details = { ...e.step_details, [key]: { ...e.step_details?.[key], status } }
    // Reviewing a subtask supersedes a previous explicit department override.
    if (subtask && details[task.name]?.status != null) {
      const { status: _oldStatus, ...rest } = details[task.name]
      details[task.name] = rest
    }
    return { ...e, step_details: details }
  }
  return { ...next, assets: next.assets.map(patch), shots: next.shots.map(patch) }
}

/** The first thing to create on an empty page: an asset, a sequence, then a shot; null once the page has rows. */
export function firstToCreate(state: ProductionState, mode: 'asset' | 'shot'): 'asset' | 'seq' | 'shot' | null {
  if (mode === 'asset') return state.assets.length ? null : 'asset'
  if (!state.sequences.length) return 'seq'
  return state.shots.length ? null : 'shot'
}

export function trackingLocked(state: ProductionState, entity: TrackingEntity): boolean {
  return 'seq_id' in entity && Boolean(entity.locked || state.sequences.find(s => s.id === entity.seq_id)?.locked)
}

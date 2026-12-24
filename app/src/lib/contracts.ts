// Front side of the FLUX contracts (bricks, ADR 0096, PRODUCT_GOAL step 1): TS mirror of
// the JSON shapes of backend/providers/wire.py, plus pure helpers to address an entity in
// the contract routes. Provider agnostic: the same values come back whether the project is
// served by the FLUX backend or by Kitsu. Pure module, no React, no fetch: the client is
// api/contracts.ts, the hooks hooks/useContracts.ts.
//
// Keep in step with wire.py: a field added there is added here (and in both providers).
// The only write is the live lock; other writes will come as new contracts (PRODUCT_GOAL §5).

/** Bare kind as used in URLs. Payloads carry the full key ("entity:shot"). */
export type EntityKind = 'asset' | 'episode' | 'sequence' | 'shot'
export const ENTITY_KINDS: readonly EntityKind[] = ['asset', 'episode', 'sequence', 'shot']

/** Logical address of an entity, no backend id. The parent is part of the address. */
export interface EntityRef {
  project: string
  kind: string            // "entity:asset" | "entity:episode" | "entity:sequence" | "entity:shot"
  name: string
  parent: EntityRef | null
}

export interface Entity {
  ref: EntityRef
  id: string              // provider's own id, opaque
  type: string | null     // "type:char" for an asset, else null
  attributes: Record<string, unknown>
}

export interface Task {
  entity: EntityRef
  name: string
  steps: string[]         // "step:geo" ...
  id: string
  order: number
  status: string | null   // "status:WIP" ...
  assignees: string[]     // provider order, empty = nobody
  attributes: Record<string, unknown>
}

export interface Version {
  number: number | null   // null = live (the moving pointer)
  label: string           // "v003" | "live"
}

export interface Location {
  ref: EntityRef
  traits: Record<string, string>   // step, task, variant, format
  path: string
  version: Version
}

export interface EntityList { project: string; kind: string | null; entities: Entity[] }
export interface TaskList { entity: EntityRef; tasks: Task[] }
/** GET /entities/{p}/tasks: every task of a project, narrowed by kind and assignee. */
/** ``person``: the person key ``assignee`` resolved to (key, email, email login, full name), or null. */
export interface ProjectTaskList { project: string; kind: string | null; assignee: string | null; person: string | null; tasks: Task[] }
/** ``key`` is the name the same pipe writes in ``Task.assignees``. */
export interface Person { key: string; full_name: string; display_name: string; email: string; departments: string[]; id: string }
export interface PersonList { project: string; persons: Person[] }
export interface VersionList { ref: EntityRef; traits: Record<string, string>; versions: Version[] }

/** Who keeps the live version on a chosen vNNN, since when and why. */
export interface LiveLock { by: string; at: string; reason: string }
/** The live version of a task: automatic (lock null, it follows the newest) or locked. */
export interface LiveState {
  version: string
  newest: string
  lock: LiveLock | null
  can_lock: boolean
  formats: string[]
  /** Why the assembled asset did not follow the lock or unlock just made. */
  warnings: string[]
}
export interface LockRequest { version: string; reason: string; accept_missing: boolean }

/** Traits of a location query. ``step`` is required by the routes. */
export interface TraitsQuery { step: string; task?: string; variant?: string; format?: string }

/** "domain:value" -> [domain, value]; a bare value gives ["", value]. */
export function splitKey(key: string): [string, string] {
  const i = key.indexOf(':')
  return i < 0 ? ['', key] : [key.slice(0, i), key.slice(i + 1)]
}

/** "entity:shot" or "shot" -> "shot"; throws on an unknown kind (same rule as wire.kind_key). */
export function bareKind(kind: string): EntityKind {
  const value = kind.startsWith('entity:') ? kind.slice('entity:'.length) : kind
  if (!(ENTITY_KINDS as readonly string[]).includes(value)) {
    throw new Error(`unknown entity kind: ${kind} (expected one of ${ENTITY_KINDS.join(', ')})`)
  }
  return value as EntityKind
}

/** Ancestor chain of *ref*, root first, joined by "/" (the ?parent= of the routes); "" if none. */
export function parentParam(ref: EntityRef): string {
  const names: string[] = []
  for (let p = ref.parent; p; p = p.parent) names.unshift(p.name)
  return names.join('/')
}

/** Build a ref from a bare kind, a name and an optional parent ref. */
export function makeRef(project: string, kind: EntityKind, name: string, parent: EntityRef | null = null): EntityRef {
  return { project, kind: `entity:${kind}`, name, parent }
}

/** Two refs address the same entity (whole parent chain compared). */
export function sameRef(a: EntityRef | null, b: EntityRef | null): boolean {
  if (!a || !b) return a === b
  return a.project === b.project && a.kind === b.kind && a.name === b.name && sameRef(a.parent, b.parent)
}

/** Stable string id of a ref, for React keys and maps: "shot:EP01/SQ010/SH010". */
export function refId(ref: EntityRef): string {
  const chain = parentParam(ref)
  return `${bareKind(ref.kind)}:${chain ? `${chain}/` : ''}${ref.name}`
}

/** Query string from params, empty values dropped ("" or "?a=1&b=2"). */
export function query(params: Record<string, string | null | undefined>): string {
  const q = Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v as string)}`)
  return q.length ? `?${q.join('&')}` : ''
}

/** "/{kind}/{name}?parent=" part of the per-entity routes, plus extra params. */
export function entityPath(ref: EntityRef, extra: Record<string, string | null | undefined> = {}): string {
  const base = `/${bareKind(ref.kind)}/${encodeURIComponent(ref.name)}`
  return base + query({ parent: parentParam(ref), ...extra })
}

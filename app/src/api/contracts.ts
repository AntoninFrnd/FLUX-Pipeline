// contracts.ts — calls of the contract routes (/entities, /locations), provider agnostic.
//
// The backend picks the provider per project (pipe.yaml: native or Kitsu); the front never
// knows which one answers. Errors are those of apiCall: `status` + `detail` on the Error
// (404 unknown project / entity / nothing published, 400 bad address, 503 provider down or
// pipe.yaml unusable, with the reason in the message).

import { apiCall } from './client'
import {
  entityPath, query,
  type Entity, type EntityKind, type EntityList, type EntityRef, type LiveState, type Location, type LockRequest,
  type PersonList,
  type ProjectTaskList,
  type TaskList,
  type TraitsQuery, type VersionList,
} from '../lib/contracts'

const TIMEOUT = 15000   // Kitsu may be remote; fail clearly instead of hanging

const p = (project: string) => encodeURIComponent(project)

export const contracts = {
  /** Entities of *project*, by bare kind; *parent* is the ancestor chain ("SQ010", "EP01/SQ010", "EP01"). */
  listEntities: (project: string, kind?: EntityKind, parent?: string) =>
    apiCall<EntityList>('GET', `/entities/${p(project)}${query({ kind, parent })}`, undefined, TIMEOUT),

  getEntity: (ref: EntityRef) =>
    apiCall<Entity>('GET', `/entities/${p(ref.project)}${entityPath(ref)}`, undefined, TIMEOUT),

  /** Tasks of an entity (a shot: its own and the inherited ones). */
  listTasks: (ref: EntityRef) => {
    const [path, qs] = splitQuery(entityPath(ref))
    return apiCall<TaskList>('GET', `/entities/${p(ref.project)}${path}/tasks${qs}`, undefined, TIMEOUT)
  },

  /** Every task of *project* in one read; *assignee* is resolved through the persons
   *  (key, email, email login, full name), then matched case and spacing insensitive. */
  listProjectTasks: (project: string, opts: { kind?: EntityKind; assignee?: string } = {}) =>
    apiCall<ProjectTaskList>('GET', `/entities/${p(project)}/tasks${query({ kind: opts.kind, assignee: opts.assignee })}`, undefined, TIMEOUT),

  /** People who can be assigned on *project* (persons of the pipe serving its entities). */
  listPersons: (project: string) =>
    apiCall<PersonList>('GET', `/entities/${p(project)}/persons`, undefined, TIMEOUT),

  /** Published path of a version (default live); 404 when nothing is published. */
  resolveLocation: (ref: EntityRef, traits: TraitsQuery, version: string = 'live') =>
    apiCall<Location>('GET', `/locations/${p(ref.project)}${entityPath(ref, { ...traits, version })}`, undefined, TIMEOUT),

  /** Published versions, oldest first (never "live"). */
  listVersions: (ref: EntityRef, traits: TraitsQuery) => {
    const [path, qs] = splitQuery(entityPath(ref, { ...traits }))
    return apiCall<VersionList>('GET', `/locations/${p(ref.project)}${path}/versions${qs}`, undefined, TIMEOUT)
  },

  /** Live version of a task, every format at once; 404 when nothing is published. */
  getLive: (ref: EntityRef, traits: TraitsQuery) =>
    apiCall<LiveState>('GET', liveUrl(ref, traits), undefined, TIMEOUT),

  /** Keep live on a chosen version; 409 lists the formats that version lacks. */
  lockLive: (ref: EntityRef, traits: TraitsQuery, lock: LockRequest) =>
    apiCall<LiveState>('PUT', liveUrl(ref, traits), lock),

  /** Live goes back to the newest version. */
  unlockLive: (ref: EntityRef, traits: TraitsQuery) =>
    apiCall<LiveState>('DELETE', liveUrl(ref, traits)),
}

function liveUrl(ref: EntityRef, traits: TraitsQuery): string {
  const [path, qs] = splitQuery(entityPath(ref, { ...traits }))
  return `/locations/${p(ref.project)}${path}/live${qs}`
}

function splitQuery(path: string): [string, string] {
  const i = path.indexOf('?')
  return i < 0 ? [path, ''] : [path.slice(0, i), path.slice(i)]
}

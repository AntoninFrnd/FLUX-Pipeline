// usdAssembly.ts — what the assembled USD of an asset, a decor or a shot loads, and the versions chosen for a shot.

import { apiCall } from './client'
import { entityPath, type EntityRef, type LiveLock } from '../lib/contracts'

export type LineState = 'current' | 'outdated' | 'pinned' | 'chosen' | 'missing' | 'unused'

export interface AssemblyProblem {
  code: string
  message: string
  where: string            // the line or the copy it is about, '' for the whole file
}

/** What one task publishes for the assembled file, or for one element of it. */
export interface AssemblyLine {
  key: string
  department: string
  step: string             // 'sequence' for what the sequence shares, '' for the dressing of a decor
  task: string
  variant: string
  element: string          // 'hero01' when each element has its own file
  is_shared: boolean
  version: string | null   // what the file holds
  live: string | null
  newest: string | null
  state: LineState
  lock: LiveLock | null
  choice: { version: string; by: string; reason: string; at: string } | null
  versions: string[]       // what a shot can choose, newest first
}

export interface Assembly {
  files: string[]          // the assembled file first
  waiting: AssemblyProblem[]
  lines: AssemblyLine[]
  assets: Record<string, number>
}

function address(entity: EntityRef, action = '', params: Record<string, string> = {}): string {
  const [path, query] = entityPath(entity, params).split('?')
  return `/usd-assembly/${encodeURIComponent(entity.project)}${path}${action}${query ? `?${query}` : ''}`
}

/** Assembly of an asset, a decor or a shot; 404 when the project does not know it. */
export const readAssembly = (entity: EntityRef) => apiCall<Assembly>('GET', address(entity))

/** Load the live versions of an asset that waits, although its departments do not go together. */
export const loadLiveVersions = (asset: EntityRef) => apiCall<Assembly>('POST', address(asset, '/use-live'))

/** One variant of an asset. A retired one is no longer offered; a shot that already picked it still loads it. */
export interface AssetVariant {
  set: string
  name: string
  is_default: boolean
  retired: '' | 'flux' | 'department'   // who retired it; a department takes it back by publishing
}

export const listVariants = (asset: EntityRef) => apiCall<AssetVariant[]>('GET', address(asset, '/variants'))

export const retireVariant = (asset: EntityRef, variant: AssetVariant, retired: boolean) =>
  apiCall<AssetVariant[]>('POST', address(asset, '/variants'), { set: variant.set, name: variant.name, retired })

export const assembleShot = (shot: EntityRef) => apiCall<Assembly>('POST', address(shot, '/assemble'))

/** Keep *line* of the shot on *version*; 'live' shows this task and still follows its publishes. */
export const chooseVersion = (shot: EntityRef, line: string, version: string, reason: string) =>
  apiCall<Assembly>('POST', address(shot, '/choice'), { line, version, reason })

export const releaseVersion = (shot: EntityRef, line: string) =>
  apiCall<Assembly>('DELETE', address(shot, '/choice', { line }))

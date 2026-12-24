// usdAssembly.ts — what the assembled USD of an asset or a shot loads (/usd-assembly, read only).

import { apiCall } from './client'
import { entityPath, type EntityRef, type LiveLock } from '../lib/contracts'

export type LineState = 'current' | 'outdated' | 'pinned' | 'missing'

/** One department of the assembled file. */
export interface AssemblyLine {
  department: string
  step: string
  task: string
  variant: string
  version: string | null   // what the file holds
  live: string | null
  newest: string | null
  state: LineState
  lock: LiveLock | null
}

export interface Assembly {
  files: string[]
  waiting: string[]        // "code: message"
  lines: AssemblyLine[]
}

/** Assembly of an asset or a shot; 404 when the project does not know it. */
export const readAssembly = (entity: EntityRef) =>
  apiCall<Assembly>('GET', `/usd-assembly/${encodeURIComponent(entity.project)}${entityPath(entity)}`)

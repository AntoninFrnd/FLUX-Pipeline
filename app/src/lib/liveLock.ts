// The live version of a task, pure part (no React, no fetch): which task a published
// file belongs to, and what to say when a publish left live on a locked version.

import { formatVersion, parseFilename } from './fluxNaming'
import type { TraitsQuery } from './contracts'

type Tr = (fr: string, en: string) => string

/** One entry per task the *files* were published by, in the order first met. A name
 *  that is not a FLUX publish name has no live version and gives nothing. */
export function liveTraitsOfFiles(files: string[]): TraitsQuery[] {
  const found = new Map<string, TraitsQuery>()
  for (const file of files) {
    const parsed = parseFilename(file)
    if (!parsed) continue
    const { step, task, variant } = parsed
    found.set(`${step}|${task}|${variant}`, { step, task, variant })
  }
  return [...found.values()]
}

/** The warning for a publish reply carrying ``live_lock``, else null. */
export function heldWarning(tr: Tr, reply: unknown): string | null {
  const published = (reply ?? {}) as PublishReply
  const lock = published.live_lock
  if (!lock) return null
  const version = publishedVersion(published)
  const fr = version ? `${version} est publiée` : 'La nouvelle version est publiée'
  const en = version ? `${version} is published` : 'The new version is published'
  return tr(
    `${fr}, live reste sur ${lock.version}, bloquée par ${lock.by} : ${lock.reason}`,
    `${en}, live stays on ${lock.version}, locked by ${lock.by}: ${lock.reason}`,
  )
}

// Publish routes name the new version differently: a label, a number, or only the path.
interface PublishReply {
  live_lock?: { version: string; by: string; reason: string } | null
  version_str?: string
  version?: string | number
  dest_path?: string | null
  path?: string
}

function publishedVersion(reply: PublishReply): string {
  if (reply.version_str) return reply.version_str
  if (typeof reply.version === 'number') return formatVersion(reply.version)
  if (reply.version) return reply.version
  const path = reply.dest_path || reply.path || ''
  return /_(v\d{3,})(?=[._]|$)/i.exec(path)?.[1] ?? ''
}

// Publishes of a task, shared by the task panel and the entity context menu.
import type { ProductionPublish } from '../../types'

/** vNNN of a published file name ('' when none). */
export function publishVersion(file: string): string {
  return /_(v\d{3,})(?=\.|$)/i.exec(file)?.[1] ?? ''
}

/** What the version list shows: version, format and task ("v001 · usd · geo"), since one version may exist in several formats. */
export function publishLabel(publish: ProductionPublish): string {
  const version = publishVersion(publish.file)
  if (!version) return publish.file
  const format = /\.([^.]+)$/.exec(publish.file)?.[1].toLowerCase()
  return [version, format, publish.task].filter(Boolean).join(' · ')
}

/** Newest first, by date + time (ISO date + HH:MM sort lexicographically). */
export function sortPublishes(publishes: ProductionPublish[]): ProductionPublish[] {
  return [...publishes].sort((a, b) => `${b.date} ${b.time}`.localeCompare(`${a.date} ${a.time}`))
}

/** Version of the last publish of a task ('' when nothing is published). */
export function lastVersion(publishes: ProductionPublish[] | undefined): string {
  const versions = sortPublishes(publishes ?? []).map(p => publishVersion(p.file))
  return versions.find(Boolean) ?? ''
}

/** The publish of a version, newest match first; null when absent or no version is asked. */
export function publishOfVersion(sorted: ProductionPublish[], version: string | undefined): ProductionPublish | null {
  if (!version) return null
  return sorted.find(p => publishVersion(p.file).toLowerCase() === version.toLowerCase()) ?? null
}

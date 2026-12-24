// threadParts.ts - what was said on a task: each published version with the words of its artist, its retakes and answers below.

import type { ProductionComment, ProductionPublish } from '../../types'
import { publishVersion } from './taskPublishes'

export interface PublishedVersion {
  version: string
  author: string
  date: string
  time: string
  text: string   // the comment of the publish, '' when the artist wrote none
}

export interface ThreadPart {
  published: PublishedVersion | null   // null = said before anything was published
  comments: ProductionComment[]
}

type Dated = { date: string; time: string }

const byDate = (a: Dated, b: Dated): number => `${a.date} ${a.time}`.localeCompare(`${b.date} ${b.time}`)

/** The whole thread, oldest first. */
export function taskThread(publishes: ProductionPublish[], comments: ProductionComment[]): ThreadPart[] {
  const parts: ThreadPart[] = publishedVersions(publishes).map(published => ({ published, comments: [] }))
  const before: ThreadPart = { published: null, comments: [] }

  for (const comment of [...comments].sort(byDate)) {
    const part = parts.find(({ published }) => published?.version === comment.version)
      ?? parts.filter(({ published }) => published && byDate(published, comment) <= 0).pop()
      ?? before
    part.comments.push(comment)
  }
  return before.comments.length ? [before, ...parts] : parts
}

/** One entry a version, whatever the number of its files. */
function publishedVersions(publishes: ProductionPublish[]): PublishedVersion[] {
  const versions = new Map<string, PublishedVersion>()
  for (const publish of [...publishes].sort(byDate)) {
    const version = publishVersion(publish.file)
    if (!version) continue
    const text = publish.description?.trim() ?? ''
    const known = versions.get(version)
    if (!known) versions.set(version, { version, author: publish.user, date: publish.date, time: publish.time, text })
    else if (!known.text) known.text = text
  }
  return [...versions.values()]
}

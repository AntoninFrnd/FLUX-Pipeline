// What the artist reads about the assembled asset after a USD publish (pure, no React, no fetch).

import type { UsdPublishResult } from '../api/client'

type Tr = (fr: string, en: string) => string

/** One line per thing to know: why the asset is not assembled, why it waits, what is worth a look. */
export function assetMessages(tr: Tr, component: UsdPublishResult['component']): string[] {
  if (!component) return []
  if (component.files.length === 0) {
    return component.findings.map(f => tr(`L'asset n'est pas assemblé : ${f.message}`, `The asset is not assembled: ${f.message}`))
  }

  const waiting = component.waiting.map(w =>
    tr(`L'asset garde ses versions d'avant : ${w}`, `The asset keeps its previous versions: ${w}`))
  // The blocking findings are the reasons to wait, already said.
  const warnings = component.findings.filter(f => f.level === 'warning').map(f => `Asset : ${f.message}`)
  return [...waiting, ...warnings]
}

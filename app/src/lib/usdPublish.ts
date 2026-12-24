// What the artist reads about the assembled asset or shot after a USD publish (pure, no React, no fetch).

import type { UsdPublishResult } from '../api/client'

type Tr = (fr: string, en: string) => string

/** One line per thing to know: why the asset or the shot is not assembled, why it waits, what is worth a look. */
export function assetMessages(tr: Tr, component: UsdPublishResult['component'], isShot = false): string[] {
  if (!component) return []
  const name = isShot ? tr('Le plan', 'The shot') : tr("L'asset", 'The asset')
  if (component.files.length === 0) {
    return component.findings.map(f => tr(`${name} n'est pas assemblé : ${f.message}`, `${name} is not assembled: ${f.message}`))
  }

  const waiting = component.waiting.map(w =>
    tr(`${name} garde ses versions d'avant : ${w}`, `${name} keeps its previous versions: ${w}`))
  // The blocking findings are the reasons to wait, already said.
  const warnings = component.findings.filter(f => f.level === 'warning').map(f => `${isShot ? tr('Plan', 'Shot') : 'Asset'} : ${f.message}`)
  return [...waiting, ...warnings]
}

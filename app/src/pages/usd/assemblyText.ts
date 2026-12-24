// What the Assembly tab says, pure part (no React): a line's state by word and colour,
// why an asset waits in plain words, and the entity named by the tab's own address.

import { bareKind, makeRef, type EntityRef } from '../../lib/contracts'
import type { LineState } from '../../api/usdAssembly'

type Tr = (fr: string, en: string) => string

export const STATE_COLOR: Record<LineState, string> = {
  current: 'var(--ok)',
  outdated: 'var(--warn)',
  pinned: 'var(--accent-hi)',
  missing: 'var(--err)',
}

export function stateWord(tr: Tr, state: LineState): string {
  const words: Record<LineState, string> = {
    current: tr('à jour', 'current'),
    outdated: tr('en retard', 'outdated'),
    pinned: tr('bloqué', 'pinned'),
    missing: tr('absent', 'missing'),
  }
  return words[state]
}

/** The message of a "code: message" waiting line; the codes the app knows are said in the user's language. */
export function waitingText(tr: Tr, waiting: string): string {
  const [code, ...rest] = waiting.split(': ')
  if (code === 'notAssembled') return tr('Pas encore assemblé.', 'Not assembled yet.')
  return rest.length ? rest.join(': ') : waiting
}

/** The entity of "?project=&kind=asset|shot&name=&parent=SQ010" (parent: "EP01/SQ010" in a series), null if incomplete. */
export function entityOfAddress(search: string): EntityRef | null {
  const params = new URLSearchParams(search)
  const project = params.get('project')
  const kind = params.get('kind')
  const name = params.get('name')
  if (!project || !name || (kind !== 'asset' && kind !== 'shot')) return null

  let parent: EntityRef | null = null
  const chain = (params.get('parent') ?? '').split('/').filter(Boolean)
  for (const [index, ancestor] of chain.entries()) {
    const level = index === chain.length - 1 ? 'sequence' : 'episode'
    parent = makeRef(project, level, ancestor, parent)
  }
  return makeRef(project, bareKind(kind), name, parent)
}

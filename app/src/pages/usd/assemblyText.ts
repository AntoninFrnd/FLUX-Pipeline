// What the Assembly tab says, pure part (no React): a line's name, its state by word and colour,
// why something waits in plain words, and the entity named by the tab's own address.

import { bareKind, makeRef, type EntityRef } from '../../lib/contracts'
import type { AssemblyLine, AssemblyProblem, LineState } from '../../api/usdAssembly'

type Tr = (fr: string, en: string) => string

export const STATE_COLOR: Record<LineState, string> = {
  current: 'var(--ok)',
  outdated: 'var(--warn)',
  pinned: 'var(--accent-hi)',
  chosen: 'var(--accent-hi)',
  missing: 'var(--err)',
  unused: 'var(--ink-4)',
}

export function stateWord(tr: Tr, state: LineState): string {
  const words: Record<LineState, string> = {
    current: tr('à jour', 'current'),
    outdated: tr('en retard', 'outdated'),
    pinned: tr('bloqué', 'pinned'),
    chosen: tr('choisi', 'chosen'),
    missing: tr('absent', 'missing'),
    unused: tr('pas utilisé', 'unused'),
  }
  return words[state]
}

/** Where a line comes from: its task, or what shares it. */
export function sourceText(tr: Tr, line: Pick<AssemblyLine, 'step' | 'task' | 'variant' | 'is_shared'>): string {
  if (line.is_shared) return tr('partagé par la séquence', 'shared by the sequence')
  return line.task ? `${line.task} · ${line.variant}` : tr('placement du décor', 'set dressing')
}

/** A problem in one sentence, with what it is about; the codes the app knows are said in the user's language. */
export function problemText(tr: Tr, { code, message, where }: AssemblyProblem): string {
  const known: Record<string, string> = {
    notAssembled: where ? tr('laissé de côté, son asset n’a pas encore d’USD', 'left out, its asset has no USD yet') : tr('Pas encore assemblé.', 'Not assembled yet.'),
    alembicOnly: tr('publié en alembic seulement : publie-le aussi en USD', 'published in alembic only: publish it in USD too'),
    versionGone: tr('la version choisie n’existe plus, la live est montrée', 'the chosen version is gone, live is shown'),
  }
  const text = known[code] ?? message
  return where ? `${where} : ${text}` : text
}

/** What a decor or a shot holds: "hero, lamp x2". */
export function assetsText(assets: Record<string, number>): string {
  return Object.entries(assets).map(([name, count]) => count > 1 ? `${name} x${count}` : name).join(', ')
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

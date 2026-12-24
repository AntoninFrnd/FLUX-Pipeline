import type { KeyboardEvent } from 'react'

/** Up and down arrows go from row to row of a tree, Enter opens (native on a button). */
export function moveTreeFocus(e: KeyboardEvent<HTMLElement>) {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
  e.preventDefault()

  const rows = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('.tree-row')]
  const current = rows.indexOf(document.activeElement as HTMLButtonElement)
  const next = e.key === 'ArrowDown' ? current + 1 : current - 1
  rows[next]?.focus()
}

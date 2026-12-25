// MyRetakes.tsx - home page "Tes retakes": the comments marked as retake
// (ProductionComment.kind === 'retake', TaskDetail) on a step / task assigned to the
// current artist, whoever wrote it (2026-10-09: a retake you note yourself counts too). Source = the step_details comments
// of the production store, no second store. Newest first, the whole list scrolls; a click opens the task in
// Production like "Tes tâches". A retake on a step (anim) also reaches the artist
// assigned to one of its tasks (anim|blocking), same as the activity "mine" logic.

import { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { ScrollMore } from '../../components/shared/ScrollMore'
import type { UseProductionResult } from '../../hooks/useProduction'
import { useCommentReadState } from '../../hooks/useCommentReadState'
import { useI18n } from '../../i18n'
import type { ProductionAsset, ProductionShot, ProductionState } from '../../types'
import { assigneeIncludes } from '../Production/tracking'

export interface MyRetake {
  id:      string                 // comment id
  text:    string
  author:  string
  stamp:   string                 // "YYYY-MM-DD HH:MM"
  label:   string                 // "010 0020" or "char hero"
  seq:     string                 // sequence name for a shot, type for an asset
  name:    string
  step:    string
  task:    string
}

/** Retake comments on the steps / tasks assigned to *username*, newest first. */
export function myRetakes(state: ProductionState, username: string): MyRetake[] {
  const who = username.trim().toUpperCase()
  if (!who) return []
  const out: MyRetake[] = []
  const entities: (ProductionShot | ProductionAsset)[] = [...state.shots, ...state.assets]
  for (const entity of entities) {
    const details = Object.entries(entity.step_details ?? {})
    const mine = details.filter(([, d]) => assigneeIncludes(d.assignee, who)).map(([k]) => k)
    if (!mine.length) continue
    const isShot = 'seq_id' in entity
    const seq = isShot ? state.sequences.find(s => s.id === entity.seq_id)?.name ?? '' : entity.type
    for (const [key, detail] of details) {
      const [step, task = ''] = key.split('|')
      const concerned = mine.includes(key) || (!task && mine.some(k => k.startsWith(`${key}|`)))
      if (!concerned) continue
      for (const c of detail.comments ?? []) {
        if (c.kind !== 'retake') continue
        out.push({
          id: c.id, text: c.text, author: c.author, stamp: `${c.date} ${(c.time ?? '').slice(0, 5)}`.trim(),
          label: `${seq} ${entity.name}`.trim(), seq, name: entity.name, step, task,
        })
      }
    }
  }
  return out.sort((a, b) => b.stamp.localeCompare(a.stamp) || a.id.localeCompare(b.id))
}

export function MyRetakes({ project, username, prod }: { project: string | null | undefined; username: string; prod: UseProductionResult }) {
  const navigate = useNavigate()
  const { t } = useI18n()
  const readState = useCommentReadState()
  const retakes = useMemo(() => myRetakes(prod.state, username), [prod.state, username])
  const unread = retakes.filter(r => !readState.isRead(r.id)).length

  return (
    <div style={{ display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 }}>
      <div className="list-head">
        <div className="cap">{t('hub.yourRetakes')}</div>
        {retakes.length > 0 && <span className="lbl" style={{ color: 'var(--ink-3)' }}>{unread}{unread !== retakes.length ? ` / ${retakes.length}` : ''}</span>}
      </div>
      <ScrollMore>
        {project && !prod.loading && !retakes.length && (
          <div style={{ padding: '10px 14px', fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.5 }}>{t('hub.noRetake')}</div>
        )}
        {project && retakes.map(r => {
          const read = readState.isRead(r.id)
          const where = `${r.label} · ${r.step}${r.task ? ` · ${r.task}` : ''}`
          return (
            <div key={r.id} className="row" role="button" tabIndex={0}
              style={{ padding: '7px 14px', gap: 10, cursor: 'pointer', alignItems: 'flex-start', opacity: read ? 0.6 : 1 }}
              title={where}
              onClick={() => navigate('/production', { state: { openFavorite: { project, type: r.seq, name: r.name, step: r.step, task: r.task || undefined } } })}
              onKeyDown={e => { if (e.key === 'Enter') (e.currentTarget as HTMLElement).click() }}>
              <span className="tracking-status" data-status="RTK" style={{ flexShrink: 0, marginTop: 1 }}>RTK</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 11, color: 'var(--ink)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  <span style={{ fontFamily: 'var(--mono)' }}>{r.label}</span>
                  <span style={{ color: 'var(--ink-3)' }}> · {r.task}{r.task ? ` · ${r.task}` : ''}</span>
                </div>
                <div style={{ fontSize: 11, color: 'var(--ink-2)', marginTop: 2, lineHeight: 1.4, whiteSpace: 'pre-wrap',
                  display: '-webkit-box', WebkitLineClamp: 3, WebkitBoxOrient: 'vertical', overflow: 'hidden', fontWeight: read ? 400 : 500 }}>
                  {r.text}
                </div>
                <div className="lbl" style={{ marginTop: 2 }}>{r.author} · <span style={{ color: 'var(--ink-3)' }}>{r.stamp}</span></div>
              </div>
            </div>
          )
        })}
      </ScrollMore>
    </div>
  )
}

// TaskComments: the comments of a task, newest first, under the box to write one.

import { useState } from 'react'
import { Check, X } from 'lucide-react'
import { useCommentReadState } from '../../hooks/useCommentReadState'
import { useI18n, useTr } from '../../i18n'
import type { ProductionComment } from '../../types'

export function CommentBox({ onSend }: { onSend: (text: string, asRetake: boolean) => void }) {
  const { tr } = useTr()
  const { t } = useI18n()
  const [text, setText] = useState('')
  const [asRetake, setAsRetake] = useState(false)

  const send = () => {
    if (!text.trim()) return
    onSend(text.trim(), asRetake)
    setText('')
    setAsRetake(false)
  }
  return (
    <div className="task-write">
      <textarea value={text} rows={2} onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send() }
        }}
        placeholder={tr('Écrire un commentaire…', 'Write a comment…')} aria-label={tr('Nouveau commentaire', 'New comment')} />
      <div>
        <label title={t('prod.commentRetakeHint')}>
          <input type="checkbox" checked={asRetake} onChange={e => setAsRetake(e.target.checked)} />
          {tr('À corriger (retake)', 'To fix (retake)')}
        </label>
        <button type="button" className="task-btn" disabled={!text.trim()} onClick={send} title="Ctrl+Enter">{tr('Envoyer', 'Send')}</button>
      </div>
    </div>
  )
}

export function TaskComments({ comments, onRemove }: { comments: ProductionComment[]; onRemove: (id: string) => void }) {
  const { tr } = useTr()
  if (!comments.length) return <p className="task-empty">{tr('Rien pour l’instant', 'Nothing yet')}</p>

  const newestFirst = [...comments].sort((a, b) => `${b.date} ${b.time}`.localeCompare(`${a.date} ${a.time}`))
  return <ul className="task-feed">{newestFirst.map(comment => <CommentRow key={comment.id} comment={comment} onRemove={onRemove} />)}</ul>
}

function CommentRow({ comment, onRemove }: { comment: ProductionComment; onRemove: (id: string) => void }) {
  const { tr } = useTr()
  const readState = useCommentReadState()
  const read = readState.isRead(comment.id)
  const readLabel = read ? tr('Marquer non lu', 'Mark unread') : tr('Marquer lu', 'Mark read')

  const remove = () => {
    void readState.setRead(comment.id, false)
    onRemove(comment.id)
  }
  return (
    <li data-unread={!read || undefined}>
      <header>
        <strong>{comment.author}</strong>
        <span>{[comment.date, comment.time, comment.version].filter(Boolean).join(' ')}</span>
        {comment.kind === 'retake' && <em>RETAKE</em>}
        <button type="button" aria-pressed={read} title={readLabel} aria-label={readLabel} onClick={() => void readState.setRead(comment.id, !read)}>
          <Check size={12} strokeWidth={2} />
        </button>
        <button type="button" title={tr('Supprimer', 'Delete')} aria-label={tr('Supprimer', 'Delete')} onClick={remove}>
          <X size={12} strokeWidth={2} />
        </button>
      </header>
      <p>{comment.text}</p>
    </li>
  )
}

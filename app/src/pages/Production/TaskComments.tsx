// TaskComments: what the team says on a task, as in a chat. The box to write comes first, then the newest comment.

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

export function CommentList({ comments, onRemove }: { comments: ProductionComment[]; onRemove: (id: string) => void }) {
  const { tr } = useTr()
  const readState = useCommentReadState()
  const newestFirst = comments.slice().reverse()

  const remove = (id: string) => {
    void readState.setRead(id, false)
    onRemove(id)
  }
  return (
    <ul className="task-comments">
      {newestFirst.map(comment => {
        const read = readState.isRead(comment.id)
        const readLabel = read ? tr('Marquer non lu', 'Mark unread') : tr('Marquer lu', 'Mark read')
        return (
          <li key={comment.id} data-unread={!read || undefined}>
            <header>
              <strong>{comment.author}</strong>
              <span>{[comment.date, comment.time, comment.version].filter(Boolean).join(' ')}</span>
              {comment.kind === 'retake' && <em>RETAKE</em>}
              <button type="button" aria-pressed={read} title={readLabel} aria-label={readLabel} onClick={() => void readState.setRead(comment.id, !read)}>
                <Check size={12} strokeWidth={2} />
              </button>
              <button type="button" title={tr('Supprimer', 'Delete')} aria-label={tr('Supprimer', 'Delete')} onClick={() => remove(comment.id)}>
                <X size={12} strokeWidth={2} />
              </button>
            </header>
            <p>{comment.text}</p>
          </li>
        )
      })}
    </ul>
  )
}

// TaskThread: the retakes of a task and the answers, under the version they are about, oldest first.
// The colour of a message is the role of its author on the project.

import { useEffect, useState } from 'react'
import { Check, X } from 'lucide-react'
import { rolesApi, type ProjectRole } from '../../api/roles'
import { useCommentReadState } from '../../hooks/useCommentReadState'
import { useTr } from '../../i18n'
import type { ProductionComment } from '../../types'
import type { ThreadPart } from './threadParts'

type Roles = Record<string, ProjectRole>

const ROLE_COLOR: Record<ProjectRole, string> = {
  supervisor: '#ec666f', lead: '#e0a84a', artist: '#5aa9e6', junior: '#5fb98a',
}
const ROLE_LABEL: Record<ProjectRole, string> = { supervisor: 'Supervisor', lead: 'Lead', artist: 'Artist', junior: 'Junior' }

/** Role of each artist of the project, by name in capitals. Empty when it cannot be read: the messages stay grey. */
export function useRoles(project: string | null | undefined): Roles {
  const [roles, setRoles] = useState<Roles>({})
  useEffect(() => {
    let current = true
    if (project) {
      rolesApi.get(project)
        .then(({ members }) => { if (current) setRoles(Object.fromEntries(members.map(({ name, role }) => [name.toUpperCase(), role]))) })
        .catch(() => { if (current) setRoles({}) })
    }
    return () => { current = false }
  }, [project])
  return roles
}

/** The box to write. *answering*: the artist of the task answers, anyone else asks for a retake. */
export function RetakeBox({ answering, onSend }: { answering: boolean; onSend: (text: string) => void }) {
  const { tr } = useTr()
  const [text, setText] = useState('')
  const placeholder = answering ? tr('Répondre…', 'Answer…') : tr('Écrire un retake…', 'Write a retake…')

  const send = () => {
    if (!text.trim()) return
    onSend(text.trim())
    setText('')
  }
  return (
    <div className="task-write">
      <textarea value={text} rows={2} onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send() }
        }}
        placeholder={placeholder} aria-label={placeholder} />
      <button type="button" className="task-btn" disabled={!text.trim()} onClick={send} title="Ctrl+Enter">{tr('Envoyer', 'Send')}</button>
    </div>
  )
}

export function TaskThread({ parts, roles, onRemove }: { parts: ThreadPart[]; roles: Roles; onRemove: (id: string) => void }) {
  const { tr } = useTr()
  if (!parts.length) return <p className="task-empty">{tr('Rien pour l’instant', 'Nothing yet')}</p>
  return parts.map(({ published, comments }) => (
    <section key={published?.version ?? 'before'} className="task-thread">
      {published && (
        <header>
          <strong>{published.version}</strong> <span>{published.author} · {published.date} {published.time}</span>
          {published.text && <p>{published.text}</p>}
        </header>
      )}
      {comments.length > 0 && (
        <ul>{comments.map(comment => <Message key={comment.id} comment={comment} role={roles[comment.author.toUpperCase()]} onRemove={onRemove} />)}</ul>
      )}
    </section>
  ))
}

function Message({ comment, role, onRemove }: { comment: ProductionComment; role?: ProjectRole; onRemove: (id: string) => void }) {
  const { tr } = useTr()
  const readState = useCommentReadState()
  const read = readState.isRead(comment.id)
  const readLabel = read ? tr('Marquer non lu', 'Mark unread') : tr('Marquer lu', 'Mark read')
  const color = role ? ROLE_COLOR[role] : 'var(--ink-3)'

  const remove = () => {
    void readState.setRead(comment.id, false)
    onRemove(comment.id)
  }
  return (
    <li style={{ borderLeftColor: color }}>
      <div>
        <strong style={{ color }}>{comment.author}</strong>
        <span>{[role && ROLE_LABEL[role], `${comment.date} ${comment.time}`].filter(Boolean).join(' · ')}</span>
        <button type="button" aria-pressed={read} title={readLabel} aria-label={readLabel} onClick={() => void readState.setRead(comment.id, !read)}>
          <Check size={12} strokeWidth={2} />
        </button>
        <button type="button" title={tr('Supprimer', 'Delete')} aria-label={tr('Supprimer', 'Delete')} onClick={remove}>
          <X size={12} strokeWidth={2} />
        </button>
      </div>
      <p>{comment.text}</p>
    </li>
  )
}

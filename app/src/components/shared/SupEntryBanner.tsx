// SupEntryBanner — a supervisor is inside another artist's account (ADR 0087).
// Always visible while it lasts, with the only way back. Flat fill, no glow.

import { useState } from 'react'
import { UserRound } from 'lucide-react'
import { api } from '../../api/client'
import type { Settings } from '../../types'
import { useTr } from '../../i18n'

export function SupEntryBanner({ entry }: { entry: NonNullable<Settings['sup_entry']> }) {
  const { tr } = useTr()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const leave = async () => {
    setBusy(true)
    setError('')
    try {
      await api.updateSettings({ username: entry.by })
      window.location.reload()
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : tr('Retour impossible.', 'Could not go back.'))
      setBusy(false)
    }
  }

  return (
    <div role="status" style={{
      display: 'flex', alignItems: 'center', gap: 10, padding: '6px 14px',
      background: 'var(--accent-soft)', borderBottom: '1px solid var(--rule-2)',
      fontFamily: 'var(--sans)', fontSize: 11, color: 'var(--ink)',
    }}>
      <UserRound size={13} strokeWidth={1.75} aria-hidden />
      <span style={{ flex: 1 }}>
        {tr('Connecté en tant que', 'Signed in as')} <strong>{entry.user}</strong>{tr(', ouvert par', ', opened by')} {entry.by} {tr('sur le projet', 'on the project')} {entry.project}{tr(' seulement.', ' only.')}
        {error && <span style={{ color: 'var(--err)', marginLeft: 8 }}>{error}</span>}
      </span>
      <button type="button" className="btn" disabled={busy} onClick={() => void leave()}>
        {tr('Revenir à mon compte', 'Back to my account')}
      </button>
    </div>
  )
}

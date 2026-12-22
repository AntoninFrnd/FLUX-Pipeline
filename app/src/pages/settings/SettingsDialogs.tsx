// SettingsDialogs.tsx - the two guarded confirmations of the Settings page (moved from
// TitleBar with the settings popover, retake 06): open Avance (type Understand) and
// uninstall FLUX (type the phrase, list what goes / stays).

import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { useTr } from '../../i18n'

/* ── "Parametres avances": warning, then type Understand (N8) ── */
const ADVANCED_PHRASE = 'Understand'

export function AdvancedConfirm({ onConfirm, onCancel }: { onConfirm: () => void; onCancel: () => void }) {
  const { tr } = useTr()
  const [typed, setTyped] = useState('')
  const match = typed === ADVANCED_PHRASE
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel() }
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [onCancel])
  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.55)', zIndex: 10000, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <div style={{ background: 'var(--paper)', border: '1px solid var(--rule-2)', borderRadius: 10, padding: '22px 24px', minWidth: 340, maxWidth: 420, boxShadow: 'var(--shadow)' }}>
        <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--ink)', marginBottom: 10 }}>{tr('Parametres avances', 'Advanced settings')}</div>
        <div style={{ fontSize: 11, color: 'var(--ink-3)', marginBottom: 14, lineHeight: 1.5 }}>
          {tr('Modifier ces reglages peut casser le projet (unites USD, stockage des versions, publish). A ne toucher que si tu sais ce que tu fais.', 'Changing these settings can break the project (USD units, version storage, publish). Only touch them if you know what you are doing.')}
        </div>
        <div style={{ fontSize: 11, color: 'var(--ink-2)', marginBottom: 8 }}>
          {tr('Tape', 'Type')} <code style={{ fontFamily: 'var(--mono)', fontSize: 11, background: 'var(--paper-2)', border: '1px solid var(--rule)', borderRadius: 4, padding: '1px 5px', color: 'var(--ink)' }}>{ADVANCED_PHRASE}</code> {tr('pour continuer.', 'to continue.')}
        </div>
        <input
          autoFocus value={typed} onChange={e => setTyped(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && match) onConfirm() }}
          placeholder={ADVANCED_PHRASE} spellCheck={false} autoCapitalize="off" autoCorrect="off"
          style={{ width: '100%', boxSizing: 'border-box', marginBottom: 18, padding: '7px 10px', fontSize: 12, fontFamily: 'var(--mono)',
                   background: 'var(--paper-2)', color: 'var(--ink)', border: `1px solid ${match ? 'var(--rule-3)' : 'var(--rule-2)'}`, borderRadius: 6, outline: 'none' }}
        />
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <div className="btn ghost" onClick={onCancel} style={{ cursor: 'pointer' }}>{tr('Annuler', 'Cancel')}</div>
          <div className="btn primary" onClick={() => { if (match) onConfirm() }}
               style={{ cursor: match ? 'pointer' : 'not-allowed', opacity: match ? 1 : 0.5 }}>
            {tr('Ouvrir', 'Open')}
          </div>
        </div>
      </div>
    </div>
  )
}

/* ── "Desinstaller FLUX": list what goes / stays, then type the phrase ── */
const UNINSTALL_PHRASE = 'Understand'
type UninstallPlan = { remove: { label: string; paths: string[] }[]; keep: string[] }

export function UninstallConfirm({ onCancel }: { onCancel: () => void }) {
  const { tr } = useTr()
  const [typed, setTyped] = useState('')
  const [plan, setPlan] = useState<UninstallPlan | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const match = typed === UNINSTALL_PHRASE
  useEffect(() => {
    api.getUninstallPlan().then(setPlan).catch(e => setError(e instanceof Error ? e.message : String(e)))
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onCancel() }
    document.addEventListener('keydown', h)
    return () => document.removeEventListener('keydown', h)
  }, [onCancel])

  const run = async () => {
    if (!match || busy) return
    setBusy(true); setError('')
    const res = await window.electronAPI?.uninstallFlux?.()
    if (!res) { setError(tr('Desinstallation indisponible dans cette fenetre.', 'Uninstall is not available in this window.')); setBusy(false); return }
    if (!res.ok) {
      setError(res.reason === 'dev'
        ? tr("Mode dev : FLUX n'est pas installe, la desinstallation ne marche que dans FLUX installe.", 'Dev mode: FLUX is not installed, uninstalling only works in an installed FLUX.')
        : tr(`Le desinstalleur n'a pas pu demarrer : ${res.reason}`, `The uninstaller could not start: ${res.reason}`))
      setBusy(false)
    }
    // ok: the uninstaller is running and FLUX quits.
  }

  const code = { fontFamily: 'var(--mono)', fontSize: 11, background: 'var(--paper-2)', border: '1px solid var(--rule)', borderRadius: 4, padding: '1px 5px', color: 'var(--ink)' } as const
  const ready = match && !busy
  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.55)', zIndex: 10000, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
      <div style={{ background: 'var(--paper)', border: '1px solid var(--rule-2)', borderRadius: 10, padding: '22px 24px', width: 480, maxWidth: '92vw', maxHeight: '86vh', display: 'flex', flexDirection: 'column', boxShadow: 'var(--shadow)' }}>
        <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--ink)', marginBottom: 10 }}>{tr('Desinstaller FLUX', 'Uninstall FLUX')}</div>
        <div style={{ fontSize: 11, color: 'var(--ink-3)', marginBottom: 12, lineHeight: 1.5 }}>
          {tr('FLUX se ferme et son desinstalleur se lance. Il retire l\'application et tout ce que FLUX a ajoute sur ce poste. C\'est le meme que', 'FLUX closes and its uninstaller starts. It removes the application and everything FLUX added on this machine. It is the same as')} <code style={code}>Uninstall FLUX.exe</code> {tr('a cote de FLUX.exe.', 'next to FLUX.exe.')}
        </div>
        <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', marginBottom: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div>
            <div className="cap" style={{ marginBottom: 4 }}>{tr('Supprime', 'Removes')}</div>
            {!plan && !error && <div style={{ fontSize: 11.5, color: 'var(--ink-4)' }}>{tr('Analyse du poste...', 'Scanning the machine...')}</div>}
            {plan && plan.remove.length === 0 && (
              <div style={{ fontSize: 11.5, color: 'var(--ink-4)' }}>{tr('Aucune trace FLUX dans les logiciels.', 'No FLUX trace in the software.')}</div>
            )}
            {plan?.remove.map(r => (
              <div key={r.label} style={{ marginBottom: 5 }}>
                <div style={{ fontSize: 11, color: 'var(--ink)' }}>{r.label}</div>
                {r.paths.slice(0, 4).map(p => (
                  <div key={p} title={p} style={{ fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-4)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p}</div>
                ))}
                {r.paths.length > 4 && (
                  <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>+ {r.paths.length - 4} {tr('autre(s)', 'other(s)')}</div>
                )}
              </div>
            ))}
            <div style={{ fontSize: 11.5, color: 'var(--ink-3)' }}>{tr('+ l\'application FLUX, ses raccourcis et son entree dans Windows', '+ the FLUX application, its shortcuts and its Windows entry')}</div>
          </div>
          {plan && (
            <div>
              <div className="cap" style={{ marginBottom: 4 }}>{tr('Garde', 'Keeps')}</div>
              {plan.keep.map(k => <div key={k} style={{ fontSize: 11.5, color: 'var(--ink-3)', lineHeight: 1.5 }}>{k}</div>)}
            </div>
          )}
        </div>
        {error && <div style={{ fontSize: 11, color: 'var(--err)', marginBottom: 10, whiteSpace: 'pre-wrap' }}>{error}</div>}
        <div style={{ fontSize: 11, color: 'var(--ink-2)', marginBottom: 8 }}>
          {tr('Tape', 'Type')} <code style={code}>{UNINSTALL_PHRASE}</code> {tr('pour confirmer.', 'to confirm.')}
        </div>
        <input
          autoFocus value={typed} onChange={e => setTyped(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') void run() }}
          placeholder={UNINSTALL_PHRASE} spellCheck={false} autoCapitalize="off" autoCorrect="off"
          style={{ width: '100%', boxSizing: 'border-box', marginBottom: 18, padding: '7px 10px', fontSize: 12, fontFamily: 'var(--mono)',
                   background: 'var(--paper-2)', color: 'var(--ink)', border: `1px solid ${match ? 'var(--err)' : 'var(--rule-2)'}`, borderRadius: 6, outline: 'none' }}
        />
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <div className="btn ghost" onClick={onCancel} style={{ cursor: 'pointer' }}>{tr('Annuler', 'Cancel')}</div>
          <div className="btn" onClick={() => void run()}
               style={{ cursor: ready ? 'pointer' : 'not-allowed', opacity: ready ? 1 : 0.5, background: 'var(--err)', color: '#fff', borderColor: 'var(--err)' }}>
            {busy ? tr('Lancement...', 'Starting...') : tr('Desinstaller', 'Uninstall')}
          </div>
        </div>
      </div>
    </div>
  )
}

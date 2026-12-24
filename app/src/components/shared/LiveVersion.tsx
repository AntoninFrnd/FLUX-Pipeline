// LiveVersion — the version everybody reads, shown wherever published versions are
// listed: automatic (it follows the newest) or locked by someone on a chosen one.

import { useState } from 'react'
import { toast } from 'sonner'
import { contracts } from '../../api/contracts'
import { useLive, useVersions } from '../../hooks/useContracts'
import { useTr } from '../../i18n'
import type { EntityRef, LiveState, TraitsQuery } from '../../lib/contracts'
import { liveTraitsOfFiles } from '../../lib/liveLock'
import { Btn } from './ui'

/** One live line per task found in the published *files* of *entity*. */
export function LiveVersionsOfFiles({ entity, files }: { entity: EntityRef; files: string[] }) {
  const tasks = liveTraitsOfFiles(files)
  return <>
    {tasks.map(traits => <LiveVersion key={`${traits.step}|${traits.task}|${traits.variant}`} entity={entity} traits={traits}
      label={tasks.length > 1 ? `${traits.step} · ${traits.task} · ${traits.variant}` : ''} />)}
  </>
}

/** Live version of one task, with the lock and unlock buttons of who may use them. */
export function LiveVersion({ entity, traits, label }: { entity: EntityRef; traits: TraitsQuery; label?: string }) {
  const { tr } = useTr()
  const live = useLive(entity, traits)
  const [locking, setLocking] = useState(false)
  const [busy, setBusy] = useState(false)

  // Nothing published: there is no live version to show.
  if (live.error?.status === 404) return null
  if (live.error) return <div style={{ fontSize: 11, color: 'var(--err)' }}>Live : {live.error.message}</div>
  const state = live.data
  if (!state) return null

  // Every list of the screen may show this task: they all read again.
  const refresh = () => window.dispatchEvent(new Event('flux:refresh'))

  const unlock = async () => {
    setBusy(true)
    try {
      const state = await contracts.unlockLive(entity, traits)
      state.warnings.forEach(warning => toast.warning(warning))
      refresh()
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <div style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 11, marginBottom: 6 }}>
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
      {label && <span style={{ color: 'var(--ink-3)' }}>{label}</span>}
      <span style={{ color: 'var(--accent-hi)' }}>Live {state.version}</span>
      <LockSummary state={state} />
      {state.can_lock && <Btn sm ghost onClick={() => setLocking(open => !open)}>{tr('Bloquer', 'Lock')}</Btn>}
      {state.can_lock && state.lock && <Btn sm ghost disabled={busy} onClick={unlock}>{tr('Débloquer', 'Unlock')}</Btn>}
    </div>
    {locking && state.can_lock && <LockForm entity={entity} traits={traits} current={state.version}
      onClose={() => setLocking(false)} onLocked={() => { setLocking(false); refresh() }} />}
  </div>
}

function LockSummary({ state }: { state: LiveState }) {
  const { tr } = useTr()
  if (!state.lock) return <span style={{ color: 'var(--ink-3)' }}>Auto</span>
  const { by, at, reason } = state.lock
  const when = new Date(at).toLocaleString()
  const newer = state.newest === state.version ? '' : tr(` (dernière : ${state.newest})`, ` (newest: ${state.newest})`)
  return <span style={{ color: 'var(--warn)' }}>
    {tr(`Bloquée par ${by} le ${when} : ${reason}`, `Locked by ${by} on ${when}: ${reason}`)}{newer}
  </span>
}

function LockForm({ entity, traits, current, onClose, onLocked }: {
  entity: EntityRef; traits: TraitsQuery; current: string; onClose: () => void; onLocked: () => void
}) {
  const { tr } = useTr()
  const versions = useVersions(entity, traits)
  const [version, setVersion] = useState(current)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)

  const send = async (acceptMissing: boolean): Promise<void> => {
    const lock = { version, reason: reason.trim(), accept_missing: acceptMissing }
    try {
      const state = await contracts.lockLive(entity, traits, lock)
      state.warnings.forEach(warning => toast.warning(warning))
      onLocked()
    } catch (e) {
      const missing = (e as { detail?: { missing_formats?: string[] } }).detail?.missing_formats
      if (!missing || acceptMissing) {
        toast.error((e as Error).message)
        return
      }
      const list = missing.join(', ')
      const agreed = window.confirm(tr(
        `${version} n'existe pas en ${list}. Bloquer quand même sur ${version} ?`,
        `${version} does not exist in ${list}. Lock on ${version} anyway?`,
      ))
      if (agreed) await send(true)
    }
  }

  const submit = async () => {
    setBusy(true)
    await send(false)
    setBusy(false)
  }

  return <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
    <select value={version} onChange={e => setVersion(e.target.value)} aria-label="Version">
      {versions.data?.map(v => <option key={v.label} value={v.label}>{v.label}</option>)}
    </select>
    <input value={reason} onChange={e => setReason(e.target.value)} placeholder={tr('Raison (obligatoire)', 'Reason (required)')}
      style={{ flex: 1, minWidth: 180 }} />
    <Btn sm primary disabled={busy || !reason.trim()} onClick={submit}>{tr('Confirmer', 'Confirm')}</Btn>
    <Btn sm ghost onClick={onClose}>{tr('Annuler', 'Cancel')}</Btn>
  </div>
}

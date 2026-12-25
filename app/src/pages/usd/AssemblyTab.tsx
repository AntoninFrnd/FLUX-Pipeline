// AssemblyTab — which version and task of each element the assembled USD of an asset, a decor
// or a shot loads, against live, and the version chosen for a shot. Also a page of its own
// (/usd-assembly), without Production.

import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { toast } from 'sonner'
import { chooseVersion, readAssembly, releaseVersion, loadLiveVersions, type AssemblyLine } from '../../api/usdAssembly'
import { LiveVersion } from '../../components/shared/LiveVersion'
import { Btn } from '../../components/shared/ui'
import { useContractQuery } from '../../hooks/useContracts'
import { useTr } from '../../i18n'
import { bareKind, refId, type EntityRef } from '../../lib/contracts'
import { assetsText, entityOfAddress, problemText, sourceText, STATE_COLOR, stateWord } from './assemblyText'

export function AssemblyPage() {
  const { tr } = useTr()
  const entity = entityOfAddress(useLocation().search)
  return <div style={{ flex: 1, overflow: 'auto', padding: 14, display: 'flex', flexDirection: 'column' }}>
    {entity
      ? <>
          <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--ink)', marginBottom: 10 }}>{entity.name}</div>
          <AssemblyTab entity={entity} />
        </>
      : <div className="page-empty">
          {tr('Choisis un asset ou un shot dans la page USD.', 'Pick an asset or a shot in the USD page.')}
          <Link to="/usd" className="btn">{tr('Ouvrir la page USD', 'Open the USD page')}</Link>
        </div>}
  </div>
}

export function AssemblyTab({ entity }: { entity: EntityRef }) {
  const { tr } = useTr()
  const assembly = useContractQuery(`assembly|${entity.project}|${refId(entity)}`, () => readAssembly(entity))

  if (assembly.error) return <div style={{ fontSize: 12, color: 'var(--err)' }}>{assembly.error.message}</div>
  if (!assembly.data) return <div style={{ fontSize: 12, color: 'var(--ink-3)' }}>{tr('Chargement…', 'Loading…')}</div>
  const { lines, waiting, assets } = assembly.data
  const held = assetsText(assets)
  // Without a place, it is the asset itself that waits: its departments do not go together.
  const isHeld = bareKind(entity.kind) === 'asset' && waiting.some(problem => !problem.where)

  return <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxWidth: 900, fontSize: 12 }}>
    {held && <div style={{ color: 'var(--ink-2)' }}>{tr('Contient', 'Holds')} : {held}</div>}
    {waiting.map(problem => <div key={`${problem.where}|${problem.code}`} title={problem.message} style={{ color: 'var(--warn)' }}>{problemText(tr, problem)}</div>)}
    {isHeld && <HeldAsset asset={entity} />}
    {!lines.length && !waiting.length && <div style={{ color: 'var(--ink-3)' }}>{tr('Rien de publié pour l’instant.', 'Nothing published yet.')}</div>}
    {lines.length > 0 && <div style={{ border: '1px solid var(--rule)', borderRadius: 6, overflow: 'hidden' }}>
      {lines.map(line => <Line key={line.key} entity={entity} line={line} />)}
    </div>}
  </div>
}

/** Why the asset shows older versions, and the way to show the live ones without waiting. */
function HeldAsset({ asset }: { asset: EntityRef }) {
  const { tr } = useTr()
  const [busy, setBusy] = useState(false)

  const show = async () => {
    setBusy(true)
    try {
      await loadLiveVersions(asset)
      window.dispatchEvent(new Event('flux:refresh'))
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
    <span style={{ color: 'var(--ink-3)' }}>
      {tr('En attendant, l’asset garde les dernières versions qui vont ensemble.', 'Meanwhile, the asset keeps the last versions that go together.')}
    </span>
    <Btn sm ghost disabled={busy} onClick={show}>{tr('Utiliser maintenant', 'Use now')}</Btn>
  </div>
}

function Line({ entity, line }: { entity: EntityRef; line: AssemblyLine }) {
  const { tr } = useTr()
  const traits = { step: line.step, task: line.task, variant: line.variant }
  const isShot = bareKind(entity.kind) === 'shot'
  return <div style={{ borderBottom: '1px solid var(--rule)', padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 4 }}>
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.4fr 0.6fr 0.8fr', gap: 10, alignItems: 'center' }}>
      <span style={{ color: 'var(--ink)', fontWeight: 500 }}>{line.element ? `${line.department} · ${line.element}` : line.department}</span>
      <span style={{ color: 'var(--ink-3)' }}>{sourceText(tr, line)}</span>
      <span style={{ color: 'var(--ink-2)' }}>{line.version ?? '-'}</span>
      <span style={{ color: STATE_COLOR[line.state] }}>● {stateWord(tr, line.state)}</span>
    </div>
    {isShot && <ShotChoice shot={entity} line={line} />}
    {!isShot && line.live && line.task && <LiveVersion entity={entity} traits={traits} />}
  </div>
}

/** The version that somebody chose for this shot only, and the way to choose one or go back to live. */
function ShotChoice({ shot, line }: { shot: EntityRef; line: AssemblyLine }) {
  const { tr } = useTr()
  const [choosing, setChoosing] = useState(false)
  const [version, setVersion] = useState('live')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const { choice } = line

  const change = async (send: () => Promise<unknown>) => {
    setBusy(true)
    try {
      await send()
      setChoosing(false)
      setReason('')
      window.dispatchEvent(new Event('flux:refresh'))
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <div style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 11 }}>
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
      <span style={{ color: 'var(--accent-hi)' }}>Live {line.live ?? '-'}</span>
      {choice && <span style={{ color: 'var(--warn)' }}>
        {tr(`${choice.version} choisie par ${choice.by} le ${new Date(choice.at).toLocaleString()} : ${choice.reason}`,
          `${choice.version} chosen by ${choice.by} on ${new Date(choice.at).toLocaleString()}: ${choice.reason}`)}
      </span>}
      <Btn sm ghost onClick={() => setChoosing(open => !open)}>{tr('Choisir pour ce plan', 'Choose for this shot')}</Btn>
      {choice && <Btn sm ghost disabled={busy} onClick={() => change(() => releaseVersion(shot, line.key))}>{tr('Revenir au live', 'Back to live')}</Btn>}
    </div>
    {choosing && <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
      <select value={version} onChange={e => setVersion(e.target.value)} aria-label="Version">
        <option value="live">{tr('live (suit cette tâche)', 'live (follows this task)')}</option>
        {line.versions.map(label => <option key={label} value={label}>{label}</option>)}
      </select>
      <input value={reason} onChange={e => setReason(e.target.value)} placeholder={tr('Raison (obligatoire)', 'Reason (required)')}
        style={{ flex: 1, minWidth: 180 }} />
      <Btn sm primary disabled={busy || !reason.trim()} onClick={() => change(() => chooseVersion(shot, line.key, version, reason.trim()))}>{tr('Confirmer', 'Confirm')}</Btn>
      <Btn sm ghost onClick={() => setChoosing(false)}>{tr('Annuler', 'Cancel')}</Btn>
    </div>}
  </div>
}
